#!/usr/bin/env bash
# Genera el baseline (esquema.sql, privilegios.sql, semillas.sql, refrescar_matviews.sql)
# desde una BD que esté EXACTAMENTE en la versión de VERSION y limpia.
#
# Uso (desde el PC, nunca contra el VPS):
#   db/baseline/generar.sh
# Variables:
#   PG_DUMP  cómo invocar pg_dump   (por defecto: docker exec datamaps-db pg_dump -U datamaps -d datamaps)
#   PSQL     cómo invocar psql      (por defecto: docker exec -i datamaps-db psql -U datamaps -d datamaps)
# Solo LEE la BD. Escribe los tres .sql en este directorio e imprime su sha256.
set -euo pipefail
cd "$(dirname "$0")"

VERSION=$(tr -d '[:space:]' < VERSION)
: "${PG_DUMP:=docker exec datamaps-db pg_dump -U datamaps -d datamaps}"
: "${PSQL:=docker exec -i datamaps-db psql -U datamaps -d datamaps}"
# Todo lo que habla con la BD lleva `< /dev/null`: con `docker exec -i` el proceso
# hijo se tragaría el stdin del bucle que lee tablas_semilla.txt.
q() { $PSQL -X -q -At -v ON_ERROR_STOP=1 -c "$1" < /dev/null; }
copiar() { $PSQL -X -q -v ON_ERROR_STOP=1 -c "COPY ($1) TO STDOUT" < /dev/null; }
ahora=$(date -u +%Y-%m-%dT%H:%MZ)

# ── 0. La BD tiene que estar en VERSION y limpia ─────────────────────────────
estado=$(q "SELECT version || ' ' || dirty FROM schema_migrations")
if [[ "$estado" != "$VERSION false" ]]; then
    echo "✗ La BD está en «$estado» y el baseline declara VERSION=$VERSION (se espera «$VERSION false»)." >&2
    echo "  Aplica/ajusta migraciones o cambia VERSION antes de regenerar." >&2
    exit 1
fi
pg_version=$(q "SELECT split_part(version(), ' on ', 1)")

# ── 1. Qué se excluye del esquema ────────────────────────────────────────────
# a) Lo listado en excluir.txt (objetos de dev sin migración).
# b) Las particiones que crean las funciones add_*_partition al ingerir cada
#    elección: las fijas (…_default, …_generales_20230723, audit_log_*) sí viajan.
# c) Los esquemas de las extensiones que no viajan (tiger, tiger_data, topology).
excluidas=()
while read -r linea <&3; do
    linea=${linea%%#*}; linea=${linea//[[:space:]]/}
    [[ -n "$linea" ]] && excluidas+=("$linea")
done 3< excluir.txt
while read -r p <&3; do
    [[ -n "$p" ]] && excluidas+=("$p")
done 3< <(q "SELECT c.relnamespace::regnamespace || '.' || c.relname
              FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
              JOIN pg_class pa ON pa.oid = i.inhparent
             WHERE pa.relkind = 'p'
               AND c.relname NOT LIKE '%\_default'
               AND c.relname <> 'resultado_municipio_generales_20230723'
               AND c.relname NOT LIKE 'audit\_log\_%'
             ORDER BY 1")
args_excl=(--exclude-schema=tiger --exclude-schema=tiger_data --exclude-schema=topology)
for t in "${excluidas[@]}"; do args_excl+=("--exclude-table=$t"); done
echo "→ ${#excluidas[@]} tablas excluidas del esquema (excluir.txt + particiones de ejecución)"

# ── 2. esquema.sql ───────────────────────────────────────────────────────────
# Solo las extensiones que usan las migraciones: la imagen postgis trae además
# topology, tiger y fuzzystrmatch, que nadie usa y no siempre existen en otro
# Postgres. schema_migrations la crea `migrate force` en el bootstrap.
{
    echo "-- Baseline del esquema de DataMaps a la migración $VERSION."
    echo "-- Generado por db/baseline/generar.sh el $ahora desde $pg_version."
    echo "-- NO editar a mano: se regenera entero. Ver db/baseline/README.md."
    echo "-- Excluidas (excluir.txt y particiones de ejecución):"
    printf -- '--   %s\n' "${excluidas[@]}"
    echo
    $PG_DUMP --schema-only --no-owner --no-privileges \
        --exclude-table=public.schema_migrations \
        --extension=postgis --extension=btree_gist --extension=pg_trgm \
        --extension=pgcrypto --extension=pg_stat_statements \
        "${args_excl[@]}" < /dev/null \
      | grep -vE '^\\(un)?restrict ' \
      | grep -vE '^SET (transaction_timeout|idle_in_transaction_session_timeout|lock_timeout|statement_timeout)'
} > esquema.sql

# ── 2b. privilegios.sql ──────────────────────────────────────────────────────
# esquema.sql va con --no-privileges para que cargue en cualquier Postgres; los GRANT
# (el rol app_web de la 148, y los que vengan) se congelan aquí aparte. bootstrap.sh lo
# aplica tras el esquema, y el bloque inicial crea NOLOGIN los roles que falten (son del
# clúster, no de la BD; el LOGIN y la contraseña de app_web se dan a mano). En plain text
# cada GRANT/REVOKE/ALTER DEFAULT PRIVILEGES ocupa una línea.
acl=$($PG_DUMP --schema-only --no-owner \
        --exclude-table=public.schema_migrations \
        --extension=postgis --extension=btree_gist --extension=pg_trgm \
        --extension=pgcrypto --extension=pg_stat_statements \
        "${args_excl[@]}" < /dev/null \
      | grep -E '^(GRANT|REVOKE|ALTER DEFAULT PRIVILEGES) .*;$' || true)
roles=$(grep -oE '(TO|FROM|FOR ROLE) "?[A-Za-z_][A-Za-z0-9_]*"?' <<<"$acl" | awk '{print $NF}' | tr -d '"' \
        | grep -vx PUBLIC | sort -u || true)
{
    echo "-- Privilegios del baseline a la migración $VERSION (GRANT/REVOKE de pg_dump, sin el resto"
    echo "-- del esquema). Generado por generar.sh el $ahora. NO editar a mano."
    echo
    for r in $roles; do
        echo "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$r') THEN CREATE ROLE \"$r\" NOLOGIN; END IF; END \$\$;"
    done
    echo
    [[ -n "$acl" ]] && printf '%s\n' "$acl"
} > privilegios.sql

# ── 3. semillas.sql ──────────────────────────────────────────────────────────
{
    echo "-- Semillas de catálogo del baseline (migración $VERSION): COPY de las tablas de"
    echo "-- db/baseline/tablas_semilla.txt. Generado por generar.sh el $ahora."
    echo "-- NO editar a mano. Las columnas anuladas se rellenan al final o las crea un trigger."
    echo
    # raw_sources <-> raw_license_evidence se referencian mutuamente y el CHECK
    # raw_sources_licencia_evidencia_check exige la FK en las fuentes con evidencia:
    # se suelta el CHECK mientras dura la carga y se recrea, exacto, al final.
    chk=$(q "SELECT pg_get_constraintdef(oid) FROM pg_constraint
              WHERE conrelid = 'raw.raw_sources'::regclass AND conname = 'raw_sources_licencia_evidencia_check'")
    echo "-- Ciclo raw_sources <-> raw_license_evidence: el CHECK vuelve al final del fichero."
    echo "ALTER TABLE raw.raw_sources DROP CONSTRAINT raw_sources_licencia_evidencia_check;"
    echo
    tablas=()
    while read -r linea <&3; do
        linea=${linea%%#*}; linea=${linea//[[:space:]]/}
        [[ -z "$linea" ]] && continue
        tabla=${linea%%:*}; anular=""
        [[ "$linea" == *:* ]] && anular=${linea#*:}
        tablas+=("$tabla")
        esquema=${tabla%%.*}; nombre=${tabla#*.}
        # Columnas reales (sin generadas), con NULL::tipo para las anuladas.
        cols=$(q "SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position)
                    FROM information_schema.columns
                   WHERE table_schema = '$esquema' AND table_name = '$nombre'
                     AND is_generated = 'NEVER'")
        [[ -n "$cols" ]] || { echo "✗ $tabla no existe en la BD" >&2; exit 1; }
        sel=$(q "SELECT string_agg(
                        CASE WHEN column_name = ANY(string_to_array('$anular', ','))
                             THEN 'NULL::' || data_type || ' AS ' || quote_ident(column_name)
                             ELSE quote_ident(column_name) END, ', ' ORDER BY ordinal_position)
                   FROM information_schema.columns
                  WHERE table_schema = '$esquema' AND table_name = '$nombre'
                    AND is_generated = 'NEVER'")
        n=$(q "SELECT count(*) FROM $tabla")
        echo "-- $tabla ($n filas)${anular:+; anuladas: $anular}"
        echo "COPY $tabla ($cols) FROM stdin;"
        copiar "SELECT $sel FROM $tabla ORDER BY 1"
        echo '\.'
        echo
    done 3< tablas_semilla.txt

    echo "-- Secuencias de las tablas sembradas, al máximo id cargado."
    for tabla in "${tablas[@]}"; do
        esquema=${tabla%%.*}; nombre=${tabla#*.}
        q "SELECT format('SELECT setval(%L, COALESCE((SELECT max(%I) FROM %s), 0) + 1, false);',
                          pg_get_serial_sequence('$tabla', column_name), column_name, '$tabla')
             FROM information_schema.columns
            WHERE table_schema = '$esquema' AND table_name = '$nombre'
              AND column_default LIKE 'nextval(%'"
    done
    echo
    echo "-- Cierre del ciclo raw_sources <-> raw_license_evidence (la FK salió anulada)."
    q "SELECT format('UPDATE raw.raw_sources SET licencia_evidencia_id = %s WHERE source_id = %L;',
                      licencia_evidencia_id, source_id)
         FROM raw.raw_sources WHERE licencia_evidencia_id IS NOT NULL ORDER BY source_id"
    echo "ALTER TABLE raw.raw_sources ADD CONSTRAINT raw_sources_licencia_evidencia_check $chk;"
} > semillas.sql

# ── 4. refrescar_matviews.sql ────────────────────────────────────────────────
# El esquema deja las vistas materializadas WITH NO DATA y REFRESH … CONCURRENTLY
# falla sobre una vista no poblada: este fichero las puebla sin CONCURRENTLY, en
# orden de dependencias (una vista que lee otra va después).
{
    echo "-- Primer poblado de las vistas materializadas (sin CONCURRENTLY). Generado por generar.sh."
    q "WITH RECURSIVE m AS (
           SELECT oid, relnamespace::regnamespace::text AS s, relname FROM pg_class WHERE relkind = 'm'),
       e AS (
           SELECT DISTINCT r.ev_class AS hijo, d.refobjid AS padre
             FROM pg_rewrite r JOIN pg_depend d ON d.objid = r.oid AND d.classid = 'pg_rewrite'::regclass
            WHERE r.ev_class IN (SELECT oid FROM m) AND d.refobjid IN (SELECT oid FROM m)
              AND d.refobjid <> r.ev_class),
       lvl AS (
           SELECT oid, 0 AS l FROM m WHERE oid NOT IN (SELECT hijo FROM e)
           UNION ALL SELECT e.hijo, lvl.l + 1 FROM e JOIN lvl ON lvl.oid = e.padre)
       SELECT format('REFRESH MATERIALIZED VIEW %I.%I;', m.s, m.relname)
         FROM m JOIN (SELECT oid, max(l) AS l FROM lvl GROUP BY oid) x USING (oid)
        ORDER BY x.l, m.s, m.relname"
} > refrescar_matviews.sql

echo "✓ Baseline a la $VERSION:"
wc -c esquema.sql privilegios.sql semillas.sql refrescar_matviews.sql | sed 's/^/   /'
sha256sum esquema.sql privilegios.sql semillas.sql refrescar_matviews.sql | sed 's/^/   /'
