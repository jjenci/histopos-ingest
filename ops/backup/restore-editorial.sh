#!/usr/bin/env bash
# Devuelve a una BD RECONSTRUIDA (db/bootstrap.sh + ingestas) lo que ninguna ingesta
# recupera, desde un dump editorial (datamaps-editorial-FECHA.dump de backup.sh):
#
#   1. Tablas que solo escribe la app: analysis.saved_view/escenario/escenario_version,
#      geo.entidad_cambio y public.audit_log → se vacían (TRUNCATE SIN CASCADE: si una
#      tabla de fuera las referencia, aborta) y se restauran tal cual.
#   2. La cola, ops.job y ops.job_log → se FUSIONAN, no se vacían: la reingesta ya dejó
#      sus jobs y de ellos cuelgan staging.normalization_runs (y de los runs, las
#      observaciones), así que un TRUNCATE … CASCADE se llevaría los datos. Entran los
#      jobs del dump cuyo id no exista (ON CONFLICT DO NOTHING) y las líneas de log de
#      esos jobs, con id nuevo; los que chocan se quedan como los dejó la reingesta.
#   3. Catálogos editados desde /admin: raw.raw_license_evidence, raw.raw_sources,
#      elections.bloque/espectro/partido, indicadores.indicador, meta.objeto/campo/
#      tipo_relacion → merge por clave primaria (INSERT … ON CONFLICT (pk) DO UPDATE),
#      sin tocar entity_id (lo crea el trigger) ni document_id. indicadores.indicador va
#      aparte por su regla de agregación (NOT NULL desde la 164): UPDATE de los códigos que
#      ya están (sin tocar la regla si el dump no la trae o la trae a NULL) e INSERT de los
#      nuevos, que tienen que traerla: si alguno no la trae, se para y los lista.
#   4. Decisiones humanas de identidad (160), si el dump las trae: las propuestas revisadas de
#      staging.hist_identidad_propuesta se mezclan por su clave estable (fuente, unidad, tipo);
#      las filas `revision_humana` de hist.equivalencia solo entran si sus ids siguen existiendo.
#      Tras una reingesta completa las unidades y las polities tienen otro uuid y NO entrarán:
#      se avisa de cuántas y hay que rehacerlas a mano (siguen en el dump, tabla hist.equivalencia).
#
#   ops/backup/restore-editorial.sh <datamaps-editorial-FECHA.dump> <bd_destino> [--forzar-produccion] [--simular]
#
# - El dump se restaura en una BD auxiliar (<bd_destino>_editorial_tmp) y sus filas se
#   copian a un esquema de paso _editorial de la destino; TODO lo que escribe en las tablas
#   de verdad va en UNA transacción (psql -1): si algo falla, la destino queda como estaba.
# - Sobre $DB_NAME (producción) se niega salvo --forzar-produccion, y aun así solo con
#   datamaps-web, datamaps-web-prod y datamaps-worker parados (vacía tablas de la app y
#   toca la cola), como restore.sh. --simular: comprueba guardas, imprime el plan y sale.
#
# Es el camino «perdimos la BD, hemos reingerido, ahora el trabajo humano». Para
# recuperar TODO tal cual, usa restore.sh con el dump completo.
set -Eeuo pipefail
source "$(dirname "$0")/lib.sh"
cargar_config

uso() { sed -n '2,36p' "$0"; exit 2; }
forzar=0; simular=0; posicionales=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --forzar-produccion) forzar=1 ;;
        --simular) simular=1 ;;
        -h|--help) uso ;;
        -*) echo "opción desconocida: $1" >&2; uso ;;
        *) posicionales+=("$1") ;;
    esac
    shift
done
[[ ${#posicionales[@]} -eq 2 ]] || uso
dump=${posicionales[0]}; destino=${posicionales[1]}
[[ "$destino" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || morir "nombre de BD destino no válido: «$destino»"
aux=${destino}_editorial_tmp

# ── Guardas ───────────────────────────────────────────────────────────────────
# La auxiliar se BORRA al empezar y al acabar: no puede ser producción ni otra auxiliar, y
# su nombre no puede pasar de 63 bytes (Postgres lo truncaría y el DROP caería en otra BD).
(( ${#aux} <= 63 )) || morir "«$destino» es demasiado largo: la auxiliar $aux pasaría de 63 caracteres"
[[ "$destino" != *_editorial_tmp ]] || morir "«$destino» parece la auxiliar de otra ejecución: no restauro sobre ella"
[[ "$aux" != "$DB_NAME" ]] || morir "la auxiliar $aux sería $DB_NAME: elige otro destino"
if [[ "$destino" == "$DB_NAME" ]]; then
    [[ $forzar -eq 1 ]] || morir "no aplico el editorial sobre $DB_NAME sin --forzar-produccion (y con datamaps-web, datamaps-web-prod y datamaps-worker parados)"
    # Sin `docker ps` no se sabe qué corre: se falla cerrado.
    en_marcha=$(docker ps --format '{{.Names}}') || morir "docker ps falla: no puedo comprobar que web y worker estén parados"
    for c in datamaps-web datamaps-web-prod datamaps-worker; do
        if grep -qx "$c" <<<"$en_marcha"; then
            morir "$c sigue en marcha: párala antes de aplicar el editorial sobre producción"
        fi
    done
fi
dump=$(readlink -f "$dump"); [[ -f "$dump" ]] || morir "no existe $dump"

DIRECTAS=(analysis.saved_view analysis.escenario analysis.escenario_version geo.entidad_cambio)
COLA=(ops.job ops.job_log)
AUDITORIA=public.audit_log
MERGE=(raw.raw_license_evidence raw.raw_sources elections.bloque elections.espectro elections.partido
       indicadores.indicador meta.objeto meta.campo meta.tipo_relacion)
TODAS=("${MERGE[@]}" "${DIRECTAS[@]}" "${COLA[@]}" "$AUDITORIA")
# Opcionales: un dump de antes de la 160 no las trae, y una BD de antes de la 160 no las tiene.
DECISIONES=(staging.hist_identidad_propuesta hist.equivalencia)

if [[ $simular -eq 1 ]]; then
    echo "plan: restaurar $dump en $aux (se borra al acabar) y copiar sus filas a $destino._editorial"
    echo "plan: en UNA transacción sobre $destino: merge por PK de ${MERGE[*]};"
    echo "      indicadores.indicador aparte: UPDATE de los que están e INSERT de los nuevos, que traen su regla;"
    echo "      TRUNCATE sin CASCADE y copia de ${DIRECTAS[*]} $AUDITORIA;"
    echo "      fusión sin pisar (ON CONFLICT DO NOTHING) de ${COLA[*]}; secuencias al día;"
    echo "      decisiones humanas de identidad de ${DECISIONES[*]}, si las hay"
    echo "(--simular: no se ha tocado nada)"
    exit 0
fi

[[ $(q_bd "SELECT count(*) FROM pg_database WHERE datname = '$destino'" postgres) == 1 ]] || morir "la BD $destino no existe"
[[ $(q_bd "SELECT to_regclass('public.schema_migrations') IS NOT NULL" "$destino") == t ]] || morir "$destino no tiene esquema: db/bootstrap.sh antes"
inicio=$(date +%s)

log "── editorial $dump → $destino (auxiliar $aux)"
# La auxiliar nace vacía (template0): el dump editorial trae el DDL de sus tablas, y se
# restaura SIN claves foráneas, triggers ni vistas (apuntan a tablas y funciones que no
# viajan: entities, entities_auto_register, audit_log_trigger, raw.raw_documents en las
# vistas de ops.vigilancia…). Solo hacen falta las filas. No se usa TEMPLATE $destino: copiar
# una BD grande tarda y exige que nadie esté conectado a ella.
q_bd "DROP DATABASE IF EXISTS $aux WITH (FORCE)" postgres
q_bd "CREATE DATABASE $aux TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'en_US.utf8' LC_CTYPE 'en_US.utf8'" postgres
sql=$(mktemp)
limpiar() {
    q_bd "DROP DATABASE IF EXISTS $aux WITH (FORCE)" postgres >/dev/null 2>&1 || true
    q_bd "DROP SCHEMA IF EXISTS _editorial CASCADE" "$destino" >/dev/null 2>&1 || true
    docker exec "$DB_CONTAINER" rm -f /tmp/editorial.dump /tmp/editorial.lista
    rm -f "$sql"
}
trap limpiar EXIT
for e in postgis btree_gist pg_trgm pgcrypto; do q_bd "CREATE EXTENSION IF NOT EXISTS $e" "$aux"; done
docker cp "$dump" "$DB_CONTAINER:/tmp/editorial.dump"
# hist.equivalencia tiene una columna generada con hist.rango(), que tampoco viaja. Aquí solo
# hace falta para poder crear la tabla: de la auxiliar se copian las columnas no generadas.
q_bd "CREATE SCHEMA hist; CREATE FUNCTION hist.rango(a date, b date) RETURNS daterange
      LANGUAGE sql IMMUTABLE AS 'SELECT daterange(a, b)'" "$aux"
# Esquemas que menciona el dump (pg_dump -t no emite CREATE SCHEMA).
for sch in $(docker exec "$DB_CONTAINER" pg_restore -l /tmp/editorial.dump | awk '($4 == "TABLE" && $5 != "DATA") || ($4 == "SEQUENCE" && $5 != "SET") {print $5}' | sort -u); do
    q_bd "CREATE SCHEMA IF NOT EXISTS \"$sch\"" "$aux"
done
docker exec "$DB_CONTAINER" sh -c "pg_restore -l /tmp/editorial.dump | grep -vE ' (FK CONSTRAINT|TRIGGER|COMMENT|ACL|DEFAULT ACL|VIEW) ' > /tmp/editorial.lista"
docker exec "$DB_CONTAINER" pg_restore -U "$DB_USER" -d "$aux" -L /tmp/editorial.lista \
    --no-owner --no-privileges --exit-on-error /tmp/editorial.dump
log "1. dump restaurado en $aux ($(( $(date +%s) - inicio )) s)"

# ── 2. Paso: las filas del dump a _editorial.<esquema>__<tabla> de la destino ────────
# Solo las columnas que existen en las dos (no generadas, en el orden de la destino): un
# dump de otra versión del esquema no rompe por una columna de más. La tabla de paso no
# lleva restricciones (CREATE TABLE AS … WITH NO DATA). entity_id llega a NULL (lo recrea
# el trigger), y en los catálogos también document_id (apunta a datos que no viajan).
columnas() {  # columnas <tabla> <bd>: una por línea
    q_bd "SELECT column_name FROM information_schema.columns
           WHERE table_schema = '${1%%.*}' AND table_name = '${1#*.}' AND is_generated = 'NEVER'
           ORDER BY ordinal_position" "$2"
}
paso() { echo "_editorial.\"${1%%.*}__${1#*.}\""; }
clave_primaria() {  # clave_primaria <tabla> → «"a", "b"|a,b» (para el ON CONFLICT y para sacarlas del SET)
    q_bd "SELECT string_agg(quote_ident(a.attname), ', ' ORDER BY k.n) || '|' ||
                 string_agg(a.attname, ',' ORDER BY k.n)
            FROM pg_index i
            JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum, n) ON true
            JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
           WHERE i.indrelid = '$1'::regclass AND i.indisprimary" "$destino"
}
declare -A COMUNES COLS   # tabla → columnas comunes (una por línea) / «"a", "b"»
q_bd "DROP SCHEMA IF EXISTS _editorial CASCADE; CREATE SCHEMA _editorial" "$destino"
copiar_a_paso() {
    local t=$1 nulos sel
    COLS[$t]=$(awk '{printf "%s\"%s\"", (NR > 1 ? ", " : ""), $0}' <<<"${COMUNES[$t]}")
    nulos=entity_id; [[ " ${MERGE[*]} " == *" $t "* ]] && nulos="entity_id document_id"
    sel=$(awk -v nulos="$nulos" 'BEGIN {n = split(nulos, a, " "); for (i = 1; i <= n; i++) z[a[i]] = 1}
          {printf "%s%s\"%s\"", (NR > 1 ? ", " : ""), ($0 in z ? "NULL AS " : ""), $0}' <<<"${COMUNES[$t]}")
    q_bd "CREATE TABLE $(paso "$t") AS SELECT ${COLS[$t]} FROM $t WITH NO DATA" "$destino"
    psql_bd -d "$aux" -At -c "COPY (SELECT $sel FROM $t) TO STDOUT" < /dev/null \
      | psql_bd -d "$destino" -c "COPY $(paso "$t") (${COLS[$t]}) FROM STDIN"
}
for t in "${TODAS[@]}"; do
    COMUNES[$t]=$(grep -Fxf <(columnas "$t" "$aux") <(columnas "$t" "$destino") || true)
    [[ -n "${COMUNES[$t]}" ]] || morir "$t no está en el dump o no comparte columnas con $destino"
    copiar_a_paso "$t"
done
for t in "${DECISIONES[@]}"; do
    COMUNES[$t]=$(grep -Fxf <(columnas "$t" "$aux") <(columnas "$t" "$destino") || true)
    [[ -n "${COMUNES[$t]}" ]] && copiar_a_paso "$t"
done
log "2. filas copiadas a $destino._editorial ($(( $(date +%s) - inicio )) s)"

# ── 2 bis. La regla de agregación de indicadores.indicador (161-164) ──────────────────
# Desde la 164 `magnitud` y `agregacion` son NOT NULL, y Postgres valida el NOT NULL de la
# fila PROPUESTA antes de resolver un ON CONFLICT: un dump sin la regla (anterior a la 161, o
# con las columnas a NULL) tumbaría el merge entero aunque todos sus códigos ya estuvieran.
# Por eso indicador se mezcla aparte en 3a: UPDATE de los códigos que ya están (la regla del
# dump solo entra si la trae completa) e INSERT de los nuevos, que tienen que traerla: aquí
# no se inventa una regla. Se comprueba antes de escribir nada.
IND=indicadores.indicador
REGLA_IND=" magnitud agregacion peso_indicador peso_dimensiones peso_hereda "
IFS='|' read -r pk_ind pk_ind_nombres < <(clave_primaria "$IND")
[[ -n "$pk_ind" ]] || morir "$IND no tiene clave primaria: no sé mezclarla"
# Igualdad de claves entre la destino (d) y el paso (e): «(d."a", …) = (e."a", …)».
cruce_ind="($(tr ',' '\n' <<<"$pk_ind_nombres" | awk '{printf "%sd.\"%s\"", (NR > 1 ? ", " : ""), $0}')) = ($(tr ',' '\n' <<<"$pk_ind_nombres" | awk '{printf "%se.\"%s\"", (NR > 1 ? ", " : ""), $0}'))"
regla_destino=$(q_bd "SELECT count(*) || '|' || count(*) FILTER (WHERE attnotnull)
                        FROM pg_attribute
                       WHERE attrelid = '$IND'::regclass AND NOT attisdropped
                         AND attname IN ('magnitud', 'agregacion')" "$destino")
regla_dump=0
grep -qx magnitud <<<"${COMUNES[$IND]}" && grep -qx agregacion <<<"${COMUNES[$IND]}" && regla_dump=1
if [[ ${regla_destino%|*} -gt 0 && $regla_dump -eq 0 ]]; then
    log "   aviso: el dump no trae la regla de agregación de $IND (es anterior a la 161):"
    log "   los indicadores que ya están en $destino conservan la suya; los nuevos tienen que traerla"
fi
if [[ ${regla_destino#*|} -gt 0 ]]; then
    sin_regla="true"; [[ $regla_dump -eq 1 ]] && sin_regla="e.magnitud IS NULL OR e.agregacion IS NULL"
    faltan=$(q_bd "SELECT string_agg(clave, ', ' ORDER BY clave) FROM (
                     SELECT concat_ws('/', $(tr ',' '\n' <<<"$pk_ind_nombres" | awk '{printf "%se.\"%s\"", (NR > 1 ? ", " : ""), $0}')) AS clave
                       FROM $(paso "$IND") e
                      WHERE NOT EXISTS (SELECT 1 FROM $IND d WHERE $cruce_ind) AND ($sin_regla)) n" "$destino")
    [[ -z "$faltan" ]] || morir "$IND: el dump trae indicadores que no están en $destino y no tienen regla de agregación y magnitud (obligatorias desde la 164): $faltan. No invento la regla: dásela en el origen, o crea antes esos indicadores en $destino desde /admin, y repite. No se ha escrito nada."
fi

# ── 3. Una sola transacción con todo lo que escribe en las tablas de verdad ─────────
{
    echo "-- 3a. Catálogos: merge por clave primaria"
    for t in "${MERGE[@]}"; do
        if [[ "$t" == "$IND" ]]; then
            # Ver 2 bis. Las columnas de la regla van juntas (los CHECK de la 161 las atan):
            # entran las del dump solo si trae magnitud y agregacion; si no, se quedan las de
            # la destino. Sin la regla en el dump, ni se nombran.
            upd=$(grep -vxF -f <(tr ',' '\n' <<<"$pk_ind_nombres"; printf 'entity_id\ndocument_id\n') <<<"${COMUNES[$t]}" \
                  | awk -v regla="$REGLA_IND" -v con_regla="$regla_dump" '
                      index(regla, " " $0 " ") && con_regla != 1 { next }
                      { printf "%s\"%s\" = ", (n++ ? ", " : ""), $0
                        if (index(regla, " " $0 " "))
                            printf "CASE WHEN e.magnitud IS NULL OR e.agregacion IS NULL THEN d.\"%s\" ELSE e.\"%s\" END", $0, $0
                        else
                            printf "e.\"%s\"", $0 }' || true)
            # Una sola sentencia, primero el INSERT de los nuevos y luego el UPDATE de los que
            # ya estaban: el UPDATE ve la foto de antes del INSERT (no toca los recién
            # entrados) y la FK peso_indicador → indicador se comprueba al final de la
            # sentencia, así que un indicador que ya estaba puede pasar a ponderarse por uno
            # nuevo del mismo dump, y los nuevos entre sí también.
            actualizar="u AS (SELECT 1 WHERE false)"
            [[ -n "$upd" ]] && actualizar="u AS (UPDATE $t AS d SET $upd FROM $(paso "$t") e WHERE $cruce_ind RETURNING 1)"
            echo "WITH n AS (INSERT INTO $t (${COLS[$t]}) SELECT ${COLS[$t]} FROM $(paso "$t") e
                             WHERE NOT EXISTS (SELECT 1 FROM $t d WHERE $cruce_ind) RETURNING 1),
                       $actualizar
                  SELECT '$t: ' || (SELECT count(*) FROM n) || ' filas nuevas, '
                         || (SELECT count(*) FROM u) || ' actualizadas';"
            continue
        fi
        # pk = «"a", "b"» para el ON CONFLICT; pk_nombres = «a,b» para sacarlas del SET.
        IFS='|' read -r pk pk_nombres < <(clave_primaria "$t")
        [[ -n "$pk" ]] || morir "$t no tiene clave primaria: no sé mezclarla"
        upd=$(grep -vxF -f <(tr ',' '\n' <<<"$pk_nombres"; printf 'entity_id\ndocument_id\n') <<<"${COMUNES[$t]}" \
              | awk '{printf "%s\"%s\" = EXCLUDED.\"%s\"", (NR > 1 ? ", " : ""), $0, $0}' || true)
        conflicto="DO NOTHING"; [[ -n "$upd" ]] && conflicto="DO UPDATE SET $upd"
        echo "WITH m AS (INSERT INTO $t (${COLS[$t]}) SELECT ${COLS[$t]} FROM $(paso "$t")
                  ON CONFLICT ($pk) $conflicto RETURNING 1)
              SELECT '$t: ' || count(*) || ' filas insertadas o actualizadas' FROM m;"
    done
    echo "-- 3b. Directas: vaciar (sin CASCADE: una FK desde otra tabla aborta) y copiar"
    echo "TRUNCATE $(printf '%s, ' "${DIRECTAS[@]}" | sed 's/, $//');"
    for t in "${DIRECTAS[@]}"; do
        echo "INSERT INTO $t (${COLS[$t]}) SELECT ${COLS[$t]} FROM $(paso "$t");"
        echo "SELECT '$t: ' || count(*) || ' filas' FROM $t;"
    done
    # Un job cuyo comando ya no exista en ops.comando no entra (lo exige la FK). Las líneas
    # de log, solo de los jobs que entran ahora (las de un id que choca serían de OTRO job)
    # y con id nuevo de la secuencia; repetir el script no las duplica: sus jobs ya no entran.
    echo "-- 3c. La cola: fusión sin pisar lo que dejó la reingesta"
    cols_log=$(grep -vx id <<<"${COMUNES[ops.job_log]}" | awk '{printf "%s\"%s\"", (NR > 1 ? ", " : ""), $0}')
    cat <<FIN
CREATE TEMP TABLE _jobs_nuevos (id bigint PRIMARY KEY) ON COMMIT DROP;
WITH ins AS (INSERT INTO ops.job (${COLS[ops.job]})
             SELECT ${COLS[ops.job]} FROM $(paso ops.job) e
              WHERE EXISTS (SELECT 1 FROM ops.comando c WHERE c.clave = e.comando)
             ON CONFLICT DO NOTHING RETURNING id)
INSERT INTO _jobs_nuevos SELECT id FROM ins;
INSERT INTO ops.job_log ($cols_log)
SELECT $cols_log FROM $(paso ops.job_log) WHERE job_id IN (SELECT id FROM _jobs_nuevos) ORDER BY id;
SELECT 'ops.job: ' || (SELECT count(*) FROM _jobs_nuevos) || ' de ' || (SELECT count(*) FROM $(paso ops.job))
       || ' jobs del dump (el resto ya tenía id en $destino o su comando no existe); '
       || (SELECT count(*) FROM ops.job) || ' en total';
SELECT 'ops.job_log: ' || count(*) || ' líneas de esos jobs' FROM ops.job_log WHERE job_id IN (SELECT id FROM _jobs_nuevos);
FIN
    echo "-- 3c bis. Decisiones humanas de identidad (160)"
    if [[ -n "${COMUNES[staging.hist_identidad_propuesta]:-}" ]]; then
        cat <<FIN
WITH m AS (
    INSERT INTO staging.hist_identidad_propuesta
        (raw_source_id, unidad_ref, polity_id, tipo, candidatos, candidatos_clave, motivo, evidencia,
         licencia_evidencia, estado, revisado_por, revisado_en, creado_en, actualizado_en)
    SELECT e.raw_source_id, e.unidad_ref,
           CASE WHEN EXISTS (SELECT 1 FROM hist.polity p WHERE p.entity_id = e.polity_id) THEN e.polity_id END,
           e.tipo, e.candidatos, e.candidatos_clave, e.motivo, e.evidencia, e.licencia_evidencia,
           e.estado, e.revisado_por, e.revisado_en, e.creado_en, e.actualizado_en
      FROM $(paso staging.hist_identidad_propuesta) e
     WHERE e.estado <> 'pendiente'
       AND EXISTS (SELECT 1 FROM raw.raw_sources s WHERE s.source_id = e.raw_source_id)
    ON CONFLICT (raw_source_id, unidad_ref, tipo, candidatos_clave) DO UPDATE
       SET estado = EXCLUDED.estado, revisado_por = EXCLUDED.revisado_por,
           revisado_en = EXCLUDED.revisado_en, candidatos = EXCLUDED.candidatos,
           motivo = EXCLUDED.motivo, evidencia = EXCLUDED.evidencia,
           licencia_evidencia = EXCLUDED.licencia_evidencia
    RETURNING 1)
SELECT 'staging.hist_identidad_propuesta: ' || count(*) || ' propuestas revisadas' FROM m;
FIN
    fi
    if [[ -n "${COMUNES[hist.equivalencia]:-}" ]]; then
        cat <<FIN
WITH m AS (
    INSERT INTO hist.equivalencia
        (interpretation_id, polity_id, destino_id, relacion, metodo, evidencia, licencia_evidencia,
         iou, start_earliest, end_latest, confidence, assertion_id)
    SELECT e.interpretation_id, e.polity_id, e.destino_id, e.relacion, e.metodo, e.evidencia,
           e.licencia_evidencia, e.iou, e.start_earliest, e.end_latest, e.confidence, e.assertion_id
      FROM $(paso hist.equivalencia) e
     WHERE e.metodo = 'revision_humana'
       AND EXISTS (SELECT 1 FROM hist.assertion a WHERE a.id = e.assertion_id)
       AND EXISTS (SELECT 1 FROM hist.polity u
                     JOIN hist.interpretation_assertion ia ON ia.assertion_id = u.assertion_id
                    WHERE u.entity_id = e.polity_id AND ia.interpretation_id = e.interpretation_id)
       AND EXISTS (SELECT 1 FROM hist.v_polity d WHERE d.entity_id = e.destino_id)
    ON CONFLICT DO NOTHING RETURNING 1)
SELECT 'hist.equivalencia: ' || (SELECT count(*) FROM m) || ' de '
       || (SELECT count(*) FROM $(paso hist.equivalencia) WHERE metodo = 'revision_humana')
       || ' decisiones humanas aplicadas; las demás apuntan a ids de antes de la reingesta o ya estaban:'
       || ' rehazlas a mano, siguen en el dump';
FIN
    fi
    # La última: así audit_log queda como en la copia, sin las filas que los INSERT/UPDATE
    # de arriba acaban de generar.
    echo "-- 3d. audit_log"
    echo "TRUNCATE $AUDITORIA;"
    echo "INSERT INTO $AUDITORIA (${COLS[$AUDITORIA]}) SELECT ${COLS[$AUDITORIA]} FROM $(paso "$AUDITORIA");"
    echo "SELECT '$AUDITORIA: ' || count(*) || ' filas' FROM $AUDITORIA;"
    # Secuencias al día tras los inserts con id explícito: serial e identity (las dos las
    # da pg_get_serial_sequence). Nunca hacia atrás; un error aquí tumba la transacción.
    echo "-- 3e. Secuencias"
    cat <<FIN
DO \$\$
DECLARE t regclass; c name; s regclass; mx bigint;
BEGIN
    FOREACH t IN ARRAY ARRAY[$(printf "'%s', " "${TODAS[@]}" | sed 's/, $//')]::regclass[] LOOP
        FOR c IN SELECT attname FROM pg_attribute WHERE attrelid = t AND attnum > 0 AND NOT attisdropped LOOP
            s := pg_get_serial_sequence(t::text, c)::regclass;
            CONTINUE WHEN s IS NULL;
            EXECUTE format('SELECT max(%I) FROM %s', c, t) INTO mx;
            PERFORM setval(s, greatest(coalesce(mx, 0), coalesce(pg_sequence_last_value(s), 0)) + 1, false);
        END LOOP;
    END LOOP;
END
\$\$;
FIN
} > "$sql"
log "3. una transacción sobre $destino: merge, directas, cola, audit_log y secuencias"
psql_bd -d "$destino" -At -1 -f - < "$sql" | while IFS= read -r linea; do log "   $linea"; done
log "✓ editorial aplicado a $destino en $(( $(date +%s) - inicio )) s"
