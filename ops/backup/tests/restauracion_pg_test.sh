#!/usr/bin/env bash
# Prueba restore-editorial.sh y el intercambio de restore.sh contra un Postgres DE VERDAD,
# efímero: levanta su propio contenedor (PG_IMAGE, defecto postgis/postgis:16-3.5-alpine;
# la auxiliar del editorial crea la extensión postgis) y lo borra al acabar. Nunca toca
# datamaps-db. Sin docker, se salta.
#
# El esquema es mínimo pero reproduce lo que importa de la BD real: la cadena de FKs
# ops.job → staging.normalization_runs → indicadores.observacion (y normalized_records,
# ops.vigilancia), job_log → job ON DELETE CASCADE, el índice único parcial de dedupe, el
# trigger que da entity_id, el de auditoría, audit_log particionada, una columna identity,
# secuencias serial y una vista de ops.* sobre una tabla que no viaja en el dump.
#   restore-editorial.sh: las observaciones y los runs de la reingesta sobreviven; la cola
#   se fusiona sin pisar (choques por id, por dedupe y por comando inexistente) y sin
#   colgar líneas de log de un job viejo en uno nuevo; directas y audit_log como en el
#   dump; catálogos mezclados; secuencias por encima de los ids; repetirlo no duplica; y
#   una FK nueva hacia una tabla directa aborta TODO (la destino queda como estaba).
#   Con la regla de agregación NOT NULL en indicadores.indicador (164): un dump sin ella
#   (anterior a la 161) o con ella a NULL actualiza los códigos que ya están conservando su
#   regla, inserta los nuevos que la traen (también si uno que ya estaba pasa a ponderarse
#   por uno nuevo: FK del peso) y, si un código nuevo no la trae, se para y lo lista sin
#   escribir nada.
#   restore.sh --forzar-produccion sobre una BD que existe: restaura al lado, intercambia,
#   deja la vieja en _anterior; con una _anterior previa no empieza; si el pg_restore
#   falla, la destino sigue intacta.
# Uso: bash ops/backup/tests/restauracion_pg_test.sh
#   PG_CONTENEDOR=<contenedor efímero ya levantado> reutiliza uno (usuario datamaps) en vez
#   de crear otro: el initdb de la imagen postgis tarda un par de minutos. Se crean y borran
#   en él las BD origen, reconstruida, copia y copia_anterior. Nunca datamaps-db.
set -Eeuo pipefail
dir=$(cd "$(dirname "$0")/.." && pwd)
if ! docker info >/dev/null 2>&1; then echo "(sin docker: restauracion_pg_test se salta)"; exit 0; fi
tmp=$(mktemp -d)
BDS="origen reconstruida copia copia_nueva copia_anterior origen161 reconstruida164"
borrar_bds() { for b in $BDS; do docker exec "$pg" psql -U datamaps -X -q -d postgres -c "DROP DATABASE IF EXISTS $b WITH (FORCE)" >/dev/null 2>&1 || true; done; }
if [[ -n "${PG_CONTENEDOR:-}" ]]; then
    [[ "$PG_CONTENEDOR" != datamaps-db ]] || { echo "✗ PG_CONTENEDOR=datamaps-db: esta prueba crea y borra BD; usa un Postgres efímero"; exit 1; }
    pg=$PG_CONTENEDOR
    borrar_bds
    trap 'borrar_bds; rm -rf "$tmp"' EXIT
else
    pg=pg-restauracion-test-$$
    trap 'docker rm -f "$pg" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
    docker run -d --rm --name "$pg" -e POSTGRES_USER=datamaps -e POSTGRES_PASSWORD=efimera -e POSTGRES_DB=datamaps \
        "${PG_IMAGE:-postgis/postgis:16-3.5-alpine}" >/dev/null
fi
# Por TCP: el servidor temporal del initdb solo escucha en el socket.
for _ in $(seq 300); do docker exec "$pg" pg_isready -q -h 127.0.0.1 -U datamaps && break; sleep 1; done
docker exec "$pg" pg_isready -q -h 127.0.0.1 -U datamaps || { echo "✗ el Postgres efímero no arranca"; exit 1; }

q()   { docker exec "$pg" psql -U datamaps -X -At -v ON_ERROR_STOP=1 -d "$1" -c "$2" < /dev/null; }
sql() { docker exec -i "$pg" psql -U datamaps -X -q -At -v ON_ERROR_STOP=1 -d "$1"; }
# Los scripts, con la configuración apuntando al contenedor efímero. «Producción» es la BD
# datamaps del contenedor, que no se usa: así las guardas de producción no saltan.
script() {
    env -i PATH="$PATH" HOME="$tmp" BACKUP_DIR="$tmp/b" DATAMAPS_BACKUP_ENV=/dev/null REMOTE= HC_URL= \
        DB_CONTAINER="$pg" DB_USER=datamaps DB_NAME=datamaps bash "$dir/$1" "${@:2}"
}
fallos=0
igual() {  # igual <descripción> <obtenido> <esperado>
    if [[ "$2" == "$3" ]]; then echo "  ✓ $1"; else echo "  ✗ $1: «$2» ≠ «$3»"; fallos=1; fi
}

esquema() {
    cat <<'FIN'
CREATE TABLE public.schema_migrations (version bigint PRIMARY KEY, dirty boolean NOT NULL);
INSERT INTO public.schema_migrations VALUES (157, false);
CREATE SCHEMA analysis; CREATE SCHEMA geo; CREATE SCHEMA ops; CREATE SCHEMA raw;
CREATE SCHEMA elections; CREATE SCHEMA indicadores; CREATE SCHEMA meta; CREATE SCHEMA staging;
CREATE TABLE public.entities (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), tipo text);
CREATE FUNCTION public.entities_auto_register() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.entity_id IS NULL THEN
        INSERT INTO public.entities (tipo) VALUES (TG_TABLE_NAME) RETURNING id INTO NEW.entity_id;
    END IF;
    RETURN NEW;
END $$;
CREATE TABLE public.audit_log (id bigserial, table_name text NOT NULL, entity_id uuid,
    changed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (id, changed_at)) PARTITION BY RANGE (changed_at);
CREATE TABLE public.audit_log_resto PARTITION OF public.audit_log DEFAULT;
CREATE FUNCTION public.audit_log_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN INSERT INTO public.audit_log (table_name) VALUES (TG_TABLE_NAME); RETURN NEW; END $$;
CREATE TABLE analysis.saved_view (id uuid PRIMARY KEY, nombre text NOT NULL, entity_id uuid NOT NULL REFERENCES public.entities);
CREATE TRIGGER trg_saved_view_entity BEFORE INSERT ON analysis.saved_view FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register();
CREATE TABLE analysis.escenario (id bigserial PRIMARY KEY, nombre text NOT NULL, entity_id uuid NOT NULL REFERENCES public.entities);
CREATE TRIGGER trg_escenario_entity BEFORE INSERT ON analysis.escenario FOR EACH ROW EXECUTE FUNCTION public.entities_auto_register();
CREATE TABLE analysis.escenario_version (id bigserial PRIMARY KEY,
    escenario_id bigint NOT NULL REFERENCES analysis.escenario ON DELETE CASCADE, n int NOT NULL);
CREATE TABLE geo.entidad_cambio (id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, nota text);
CREATE TABLE ops.comando (clave text PRIMARY KEY);
CREATE TABLE ops.job (id bigserial PRIMARY KEY, comando text NOT NULL REFERENCES ops.comando,
    estado text NOT NULL, dedupe_key text);
CREATE UNIQUE INDEX ux_job_dedupe ON ops.job (dedupe_key)
    WHERE dedupe_key IS NOT NULL AND estado IN ('queued', 'claimed', 'running');
CREATE TABLE ops.job_log (id bigserial PRIMARY KEY, job_id bigint NOT NULL REFERENCES ops.job ON DELETE CASCADE, linea text NOT NULL);
CREATE TABLE ops.vigilancia (id serial PRIMARY KEY, job_id bigint REFERENCES ops.job ON DELETE SET NULL);
CREATE TABLE raw.raw_license_evidence (id bigserial PRIMARY KEY, texto text);
CREATE TABLE raw.raw_sources (source_id text PRIMARY KEY, nombre text,
    licencia_evidencia_id bigint REFERENCES raw.raw_license_evidence, entity_id uuid, document_id uuid);
CREATE TABLE staging.normalization_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id text NOT NULL REFERENCES raw.raw_sources, job_id bigint REFERENCES ops.job ON DELETE SET NULL);
CREATE TABLE staging.normalized_records (id bigserial PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES staging.normalization_runs ON DELETE CASCADE);
CREATE TABLE elections.bloque (clave text PRIMARY KEY, nombre text);
CREATE TABLE elections.espectro (clave text PRIMARY KEY, nombre text);
CREATE TABLE elections.partido (id bigserial PRIMARY KEY, siglas text NOT NULL, entity_id uuid);
CREATE TABLE indicadores.indicador (clave text PRIMARY KEY, nombre text, entity_id uuid);
CREATE TRIGGER audit AFTER INSERT OR UPDATE ON indicadores.indicador FOR EACH ROW EXECUTE FUNCTION public.audit_log_trigger();
CREATE TABLE indicadores.observacion (id bigserial PRIMARY KEY, indicador text NOT NULL REFERENCES indicadores.indicador,
    run_id uuid REFERENCES staging.normalization_runs, valor numeric);
CREATE TABLE meta.objeto (id serial PRIMARY KEY, clave text UNIQUE);
CREATE TABLE meta.campo (id serial PRIMARY KEY, objeto_id int REFERENCES meta.objeto, clave text);
CREATE TABLE meta.tipo_relacion (id serial PRIMARY KEY, clave text);
-- Una vista de ops.* (viaja en el dump) sobre una tabla que no viaja, como ops.v_calendario.
CREATE VIEW ops.v_runs AS SELECT j.id, count(n.id) AS runs
    FROM ops.job j LEFT JOIN staging.normalization_runs n ON n.job_id = j.id GROUP BY j.id;
-- Decisiones humanas de identidad (160): una columna generada con una función que no viaja.
CREATE SCHEMA hist;
CREATE FUNCTION hist.rango(a date, b date) RETURNS daterange LANGUAGE sql IMMUTABLE
    AS 'SELECT daterange(a, b)';
CREATE TABLE hist.assertion (id uuid PRIMARY KEY);
CREATE TABLE hist.interpretation_assertion (interpretation_id uuid, assertion_id uuid);
CREATE TABLE hist.polity (entity_id uuid PRIMARY KEY, assertion_id uuid REFERENCES hist.assertion);
CREATE VIEW hist.v_polity AS SELECT entity_id FROM hist.polity
    WHERE assertion_id = '00000000-0000-0000-0000-00000000000d';
CREATE TABLE hist.equivalencia (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), interpretation_id uuid NOT NULL,
    polity_id uuid NOT NULL REFERENCES hist.polity, destino_id uuid NOT NULL, relacion text NOT NULL,
    metodo text NOT NULL, evidencia text NOT NULL, licencia_evidencia text NOT NULL DEFAULT 'CC0-1.0',
    iou numeric, start_earliest date, end_latest date,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    confidence text NOT NULL DEFAULT 'probable', assertion_id uuid NOT NULL REFERENCES hist.assertion,
    CONSTRAINT equivalencia_unica UNIQUE NULLS NOT DISTINCT (polity_id, destino_id, relacion, start_earliest, end_latest));
CREATE TABLE staging.hist_identidad_propuesta (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_source_id text NOT NULL REFERENCES raw.raw_sources, unidad_ref text NOT NULL, polity_id uuid,
    tipo text NOT NULL, candidatos jsonb NOT NULL DEFAULT '[]', candidatos_clave text NOT NULL DEFAULT '',
    motivo text NOT NULL, evidencia jsonb NOT NULL DEFAULT '{}', licencia_evidencia text NOT NULL DEFAULT 'CC0-1.0',
    estado text NOT NULL DEFAULT 'pendiente', revisado_por text, revisado_en timestamptz,
    creado_en timestamptz NOT NULL DEFAULT now(), actualizado_en timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT hist_identidad_propuesta_unica UNIQUE (raw_source_id, unidad_ref, tipo, candidatos_clave));
CREATE UNIQUE INDEX ux_hist_identidad_propuesta_pendiente ON staging.hist_identidad_propuesta
    (raw_source_id, unidad_ref, tipo) WHERE estado = 'pendiente';
FIN
}

# El mismo esquema con la regla de agregación en indicadores.indicador (161), anulable o
# NOT NULL (164), el CHECK de la 161 que ata el peso a la media ponderada y la FK (inmediata)
# del peso a otro indicador.
esquema_regla() {  # esquema_regla <"NOT NULL" | "">
    local viejo='CREATE TABLE indicadores.indicador (clave text PRIMARY KEY, nombre text, entity_id uuid);'
    local nuevo="CREATE TABLE indicadores.indicador (clave text PRIMARY KEY, nombre text, entity_id uuid,
    magnitud text $1, agregacion text $1, peso_indicador text REFERENCES indicadores.indicador (clave),
    peso_dimensiones jsonb NOT NULL DEFAULT '{}', peso_hereda text[] NOT NULL DEFAULT '{}',
    CHECK ((agregacion IS NOT DISTINCT FROM 'media_ponderada') = (peso_indicador IS NOT NULL)));"
    local e; e=$(esquema)
    [[ "$e" == *"$viejo"* ]] || { echo "✗ esquema_regla: no encuentro el CREATE TABLE de indicador" >&2; exit 1; }
    printf '%s\n' "${e/"$viejo"/"$nuevo"}"
}

echo "→ restore-editorial.sh"
# El origen: la BD perdida, de la que queda el dump editorial.
q datamaps "CREATE DATABASE origen" >/dev/null
{ esquema; cat <<'FIN'
INSERT INTO ops.comando VALUES ('series-ingest'), ('comando-retirado');
INSERT INTO ops.job (id, comando, estado, dedupe_key) VALUES
    (1, 'series-ingest', 'succeeded', NULL), (2, 'series-ingest', 'succeeded', NULL),
    (3, 'comando-retirado', 'succeeded', NULL), (4, 'series-ingest', 'queued', 'k1'),
    (5, 'series-ingest', 'succeeded', NULL), (6, 'series-ingest', 'failed', NULL);
SELECT setval('ops.job_id_seq', 6);
INSERT INTO ops.job_log (job_id, linea) VALUES (1, 'origen j1'), (2, 'origen j2'), (3, 'origen j3'),
    (4, 'origen j4'), (5, 'origen j5 a'), (5, 'origen j5 b'), (6, 'origen j6');
INSERT INTO analysis.saved_view (id, nombre) VALUES
    ('00000000-0000-0000-0000-000000000001', 'vista uno'), ('00000000-0000-0000-0000-000000000002', 'vista dos');
INSERT INTO analysis.escenario (id, nombre) VALUES (7, 'escenario');
INSERT INTO analysis.escenario_version (escenario_id, n) VALUES (7, 1), (7, 2);
SELECT setval('analysis.escenario_id_seq', 7);
INSERT INTO geo.entidad_cambio (nota) VALUES ('a'), ('b'), ('c');
INSERT INTO raw.raw_license_evidence (texto) VALUES ('evidencia 1'), ('evidencia 2');
INSERT INTO raw.raw_sources VALUES ('ine', 'INE editado', 2, gen_random_uuid(), gen_random_uuid());
INSERT INTO elections.bloque VALUES ('izq', 'Izquierda editada');
INSERT INTO elections.espectro VALUES ('centro', 'Centro');
INSERT INTO elections.partido (siglas) VALUES ('A editado'), ('B'), ('C');
INSERT INTO indicadores.indicador VALUES ('pib', 'PIB editado', NULL);
INSERT INTO meta.objeto (clave) VALUES ('o1'), ('o2');
INSERT INTO meta.campo (objeto_id, clave) VALUES (1, 'c1');
INSERT INTO meta.tipo_relacion (clave) VALUES ('r1');
-- Decisiones de identidad: dos de personas (una con ids que siguen en la reconstruida y otra
-- no) y una automática, que no viaja; una propuesta revisada, otra revisada que allí sigue
-- pendiente, y una pendiente, que no viaja.
INSERT INTO hist.assertion VALUES ('00000000-0000-0000-0000-00000000000d'), ('00000000-0000-0000-0000-00000000000f');
INSERT INTO hist.interpretation_assertion VALUES ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-00000000000f');
INSERT INTO hist.polity VALUES ('00000000-0000-0000-0000-0000000000d1', '00000000-0000-0000-0000-00000000000d'),
    ('00000000-0000-0000-0000-0000000000f1', '00000000-0000-0000-0000-00000000000f'),
    ('00000000-0000-0000-0000-0000000000f2', '00000000-0000-0000-0000-00000000000f'),
    ('00000000-0000-0000-0000-0000000000f3', '00000000-0000-0000-0000-00000000000f');
INSERT INTO hist.equivalencia (interpretation_id, polity_id, destino_id, relacion, metodo, evidencia, assertion_id) VALUES
    ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000f1', '00000000-0000-0000-0000-0000000000d1',
     'misma', 'revision_humana', 'lo he mirado', '00000000-0000-0000-0000-00000000000f'),
    ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000f2', '00000000-0000-0000-0000-0000000000d1',
     'misma', 'revision_humana', 'ids viejos', '00000000-0000-0000-0000-00000000000f'),
    ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000f3', '00000000-0000-0000-0000-0000000000d1',
     'misma', 'qid_verificado', 'automatica', '00000000-0000-0000-0000-00000000000f');
INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref, polity_id, tipo, motivo, estado, revisado_por) VALUES
    ('ine', 'U1', '00000000-0000-0000-0000-0000000000f9', 'conflicto', 'revisada', 'rechazada', 'alguien'),
    ('ine', 'U2', NULL, 'fusion', 'revisada aqui', 'aceptada', 'alguien'),
    ('ine', 'U3', NULL, 'fusion', 'pendiente en el dump', 'pendiente', NULL);
FIN
} | sql origen >/dev/null
source "$dir/lib.sh"   # solo por EDITORIAL: el mismo -t que usa backup.sh
docker exec "$pg" pg_dump -U datamaps -d origen -Fc --no-owner --no-privileges "${EDITORIAL[@]}" > "$tmp/editorial.dump"
docker exec "$pg" pg_dump -U datamaps -d origen -Fc --no-owner --no-privileges "${EDITORIAL[@]}" \
    --exclude-table=hist.equivalencia --exclude-table=staging.hist_identidad_propuesta > "$tmp/editorial_sin_identidad.dump"
audit_origen=$(q origen "SELECT count(*) FROM public.audit_log")

# La destino: reconstruida y reingerida. Sus jobs 1 y 2 (y el 2 vivo con la dedupe k1)
# cuelgan los runs, y de los runs las observaciones.
q datamaps "CREATE DATABASE reconstruida" >/dev/null
{ esquema; cat <<'FIN'
INSERT INTO ops.comando VALUES ('series-ingest');
INSERT INTO ops.job (comando, estado, dedupe_key) VALUES ('series-ingest', 'succeeded', NULL), ('series-ingest', 'queued', 'k1');
INSERT INTO ops.job_log (job_id, linea) VALUES (1, 'reingesta j1'), (2, 'reingesta j2');
INSERT INTO ops.vigilancia (job_id) VALUES (1);
INSERT INTO raw.raw_sources (source_id, nombre) VALUES ('ine', 'INE');
INSERT INTO staging.normalization_runs (source_id, job_id) VALUES ('ine', 1), ('ine', 1);
INSERT INTO staging.normalized_records (run_id) SELECT id FROM staging.normalization_runs;
INSERT INTO indicadores.indicador (clave, nombre) VALUES ('pib', 'PIB'), ('paro', 'Paro');
INSERT INTO indicadores.observacion (indicador, run_id, valor)
    SELECT 'pib', (SELECT min(id::text)::uuid FROM staging.normalization_runs), g FROM generate_series(1, 1000) g;
INSERT INTO elections.partido (siglas) VALUES ('A');
INSERT INTO analysis.saved_view (id, nombre) VALUES ('00000000-0000-0000-0000-000000000009', 'vista de la BD nueva');
INSERT INTO hist.assertion VALUES ('00000000-0000-0000-0000-00000000000d'), ('00000000-0000-0000-0000-00000000000f');
INSERT INTO hist.interpretation_assertion VALUES ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-00000000000f');
INSERT INTO hist.polity VALUES ('00000000-0000-0000-0000-0000000000d1', '00000000-0000-0000-0000-00000000000d'),
    ('00000000-0000-0000-0000-0000000000f1', '00000000-0000-0000-0000-00000000000f'),
    ('00000000-0000-0000-0000-0000000000f3', '00000000-0000-0000-0000-00000000000f');
INSERT INTO staging.hist_identidad_propuesta (raw_source_id, unidad_ref, tipo, motivo) VALUES
    ('ine', 'U2', 'fusion', 'pendiente tras la reingesta'), ('ine', 'U4', 'fusion', 'nueva de la reingesta');
FIN
} | sql reconstruida >/dev/null

script restore-editorial.sh "$tmp/editorial.dump" reconstruida > "$tmp/salida" 2>&1 || { cat "$tmp/salida"; echo "✗ restore-editorial.sh falló"; exit 1; }
sed -n 's/^[0-9-]* [0-9:]* \(   [a-z]\)/      |\1/p' "$tmp/salida"
r() { q reconstruida "$1"; }
igual "las 1000 observaciones siguen" "$(r 'SELECT count(*) FROM indicadores.observacion')" 1000
igual "los runs siguen colgando del job 1" "$(r 'SELECT count(*) FROM staging.normalization_runs WHERE job_id = 1')" 2
igual "normalized_records y vigilancia intactos" "$(r "SELECT (SELECT count(*) FROM staging.normalized_records) || '/' || (SELECT job_id FROM ops.vigilancia)")" 2/1
igual "jobs: los de la reingesta + 5 y 6 (1-2 chocan por id, 3 sin comando, 4 por dedupe)" "$(r "SELECT string_agg(id::text, ',' ORDER BY id) FROM ops.job")" 1,2,5,6
igual "el job 1 sigue siendo el de la reingesta, sin el log del viejo" "$(r "SELECT string_agg(linea, ',' ORDER BY id) FROM ops.job_log WHERE job_id = 1")" "reingesta j1"
igual "líneas de los jobs que entran, en orden" "$(r "SELECT string_agg(linea, ',' ORDER BY id) FROM ops.job_log WHERE job_id IN (5, 6)")" "origen j5 a,origen j5 b,origen j6"
igual "saved_view como en el dump, con entity_id nuevo" "$(r "SELECT string_agg(nombre, ',' ORDER BY id) || count(entity_id) FROM analysis.saved_view")" "vista uno,vista dos2"
igual "escenario y sus versiones" "$(r 'SELECT count(*) FROM analysis.escenario_version WHERE escenario_id = 7')" 2
igual "audit_log como en el dump" "$(r 'SELECT count(*) FROM public.audit_log')" "$audit_origen"
igual "raw_sources mezclada, entity_id/document_id sin copiar" "$(r "SELECT nombre || licencia_evidencia_id || (document_id IS NULL) FROM raw.raw_sources WHERE source_id = 'ine'")" "INE editado2true"
igual "indicador mezclado sin perder los de la reingesta" "$(r "SELECT string_agg(clave || '=' || nombre, ',' ORDER BY clave) FROM indicadores.indicador")" "paro=Paro,pib=PIB editado"
igual "partido pisado por id" "$(r "SELECT string_agg(siglas, ',' ORDER BY id) FROM elections.partido")" "A editado,B,C"
# Cada secuencia (serial e identity) da un id por encima de lo que hay.
for c in "ops.job id" "ops.job_log id" "geo.entidad_cambio id" "elections.partido id" "raw.raw_license_evidence id" \
         "analysis.escenario id" "analysis.escenario_version id" "meta.objeto id" "meta.campo id" "public.audit_log id"; do
    set -- $c
    igual "secuencia de $1 por encima del máximo" \
        "$(r "SELECT nextval(pg_get_serial_sequence('$1', '$2')) > (SELECT coalesce(max($2), 0) FROM $1)")" t
done
igual "sin esquema de paso ni auxiliar" "$(r "SELECT count(*) FROM pg_namespace WHERE nspname = '_editorial'")$(q postgres "SELECT count(*) FROM pg_database WHERE datname LIKE '%_editorial_tmp'")" 00

igual "equivalencias: la humana con ids vivos entra; ni la de ids viejos ni la automática" \
    "$(r "SELECT string_agg(evidencia || '/' || metodo, ',') FROM hist.equivalencia")" "lo he mirado/revision_humana"
grep -q "hist.equivalencia: 1 de 2 decisiones humanas" "$tmp/salida" && aviso=sí || aviso=no
igual "… y avisa de las que no pudo aplicar" "$aviso" sí
igual "propuestas: la revisada entra sin un polity_id viejo, la de allí se marca, la pendiente del dump no" \
    "$(r "SELECT string_agg(unidad_ref || '=' || estado || '/' || coalesce(polity_id::text, '-') || '/' || coalesce(revisado_por, '-'), ',' ORDER BY unidad_ref) FROM staging.hist_identidad_propuesta")" \
    "U1=rechazada/-/alguien,U2=aceptada/-/alguien,U4=pendiente/-/-"

# Repetirlo no duplica nada.
script restore-editorial.sh "$tmp/editorial.dump" reconstruida > "$tmp/salida" 2>&1 || { cat "$tmp/salida"; echo "✗ la segunda pasada falló"; exit 1; }
igual "segunda pasada: mismos jobs, líneas y observaciones" \
    "$(r "SELECT (SELECT count(*) FROM ops.job) || '/' || (SELECT count(*) FROM ops.job_log) || '/' || (SELECT count(*) FROM indicadores.observacion)")" "4/5/1000"

igual "segunda pasada: las decisiones no se duplican" \
    "$(r "SELECT (SELECT count(*) FROM hist.equivalencia) || '/' || (SELECT count(*) FROM staging.hist_identidad_propuesta)")" "1/3"

# Un dump de antes de la 160 no trae las decisiones: no es un error.
script restore-editorial.sh "$tmp/editorial_sin_identidad.dump" reconstruida > "$tmp/salida" 2>&1 || { cat "$tmp/salida"; echo "✗ el dump sin decisiones de identidad falló"; exit 1; }
igual "un dump sin decisiones de identidad las deja como están" \
    "$(r "SELECT (SELECT count(*) FROM hist.equivalencia) || '/' || (SELECT count(*) FROM staging.hist_identidad_propuesta)")" "1/3"

# Una FK nueva hacia una tabla directa: TRUNCATE sin CASCADE aborta y nada se aplica.
r "UPDATE indicadores.indicador SET nombre = 'PIB local' WHERE clave = 'pib';
   CREATE TABLE public.favorito (id serial PRIMARY KEY, vista uuid REFERENCES analysis.saved_view);
   INSERT INTO public.favorito (vista) VALUES ('00000000-0000-0000-0000-000000000001')" >/dev/null
rc=0; script restore-editorial.sh "$tmp/editorial.dump" reconstruida > "$tmp/salida" 2>&1 || rc=$?
igual "con una FK nueva hacia saved_view, falla" "$([[ $rc -ne 0 ]] && grep -q 'truncate a table referenced' "$tmp/salida" && echo sí)" sí
igual "… y la destino queda como estaba (merge revertido, favorito intacto)" \
    "$(r "SELECT nombre FROM indicadores.indicador WHERE clave = 'pib'")/$(r 'SELECT count(*) FROM public.favorito')" "PIB local/1"
igual "… sin esquema de paso ni auxiliar" "$(r "SELECT count(*) FROM pg_namespace WHERE nspname = '_editorial'")$(q postgres "SELECT count(*) FROM pg_database WHERE datname LIKE '%_editorial_tmp'")" 00

echo "→ restore-editorial.sh con la regla de agregación obligatoria (164)"
# Postgres valida el NOT NULL de la fila propuesta antes de resolver un ON CONFLICT: con el
# merge genérico, un dump sin la regla tumbaba el editorial entero aunque el código existiera.
q datamaps "CREATE DATABASE reconstruida164" >/dev/null
{ esquema_regla "NOT NULL"
  echo "INSERT INTO indicadores.indicador (clave, nombre, magnitud, agregacion) VALUES ('paro', 'Paro', 'intensiva', 'no_agregable');"
} | sql reconstruida164 >/dev/null
r164() { q reconstruida164 "$1"; }
estado164() { r164 "SELECT string_agg(clave || '=' || nombre || '/' || magnitud || '/' || agregacion || '/' || coalesce(peso_indicador, '-'), ',' ORDER BY clave) FROM indicadores.indicador"; }

# El dump de antes de la 161 (sin las columnas) trae pib, que aquí no está: no se inventa su regla.
rc=0; script restore-editorial.sh "$tmp/editorial.dump" reconstruida164 > "$tmp/salida" 2>&1 || rc=$?
igual "dump sin la regla con un código nuevo: se para y lo lista" \
    "$([[ $rc -ne 0 ]] && grep -q 'no tienen regla de agregación y magnitud (obligatorias desde la 164): pib\.' "$tmp/salida" && echo sí)" sí
igual "… avisando de que el dump no trae la regla" "$(grep -q 'aviso: el dump no trae la regla de agregación' "$tmp/salida" && echo sí)" sí
igual "… sin escribir nada" "$(estado164)" "paro=Paro/intensiva/no_agregable/-"

# Con pib ya en la destino, el mismo dump entra: nombre del dump, regla de la destino.
r164 "INSERT INTO indicadores.indicador (clave, nombre, magnitud, agregacion) VALUES ('pib', 'PIB', 'extensiva', 'suma')" >/dev/null
script restore-editorial.sh "$tmp/editorial.dump" reconstruida164 > "$tmp/salida" 2>&1 || { cat "$tmp/salida"; echo "✗ restore-editorial.sh sobre la 164 con un dump sin la regla falló"; exit 1; }
igual "dump sin la regla sobre la 164: actualiza y conserva la regla de la destino" \
    "$(estado164)" "paro=Paro/intensiva/no_agregable/-,pib=PIB editado/extensiva/suma/-"

# Un dump con las columnas (161-163), alguna a NULL. paro, que ya está en la destino, pasa a
# ponderarse por peso_nuevo, que solo viene en el dump: la FK exige que entre antes (o en la
# misma sentencia) que el UPDATE de paro.
q datamaps "CREATE DATABASE origen161" >/dev/null
{ esquema_regla ""; cat <<'FIN'
INSERT INTO indicadores.indicador (clave, nombre, magnitud, agregacion, peso_indicador) VALUES
    ('pib', 'PIB 161', NULL, NULL, NULL), ('peso_nuevo', 'Peso nuevo', 'extensiva', 'suma', NULL),
    ('paro', 'Paro 161', 'intensiva', 'media_ponderada', 'peso_nuevo'),
    ('nuevo', 'Nuevo', 'extensiva', 'suma', NULL), ('nuevo_sin', 'Nuevo sin regla', NULL, NULL, NULL);
FIN
} | sql origen161 >/dev/null
docker exec "$pg" pg_dump -U datamaps -d origen161 -Fc --no-owner --no-privileges "${EDITORIAL[@]}" > "$tmp/editorial161_sin.dump"
q origen161 "DELETE FROM indicadores.indicador WHERE clave = 'nuevo_sin'" >/dev/null
docker exec "$pg" pg_dump -U datamaps -d origen161 -Fc --no-owner --no-privileges "${EDITORIAL[@]}" > "$tmp/editorial161.dump"

rc=0; script restore-editorial.sh "$tmp/editorial161_sin.dump" reconstruida164 > "$tmp/salida" 2>&1 || rc=$?
igual "dump con un código nuevo a NULL: se para y lista solo ese" \
    "$([[ $rc -ne 0 ]] && grep -q '(obligatorias desde la 164): nuevo_sin\.' "$tmp/salida" && echo sí)" sí
igual "… sin aviso (el dump trae las columnas) ni escritura" \
    "$(grep -c 'aviso: el dump no trae la regla' "$tmp/salida")/$(estado164)" "0/paro=Paro/intensiva/no_agregable/-,pib=PIB editado/extensiva/suma/-"

script restore-editorial.sh "$tmp/editorial161.dump" reconstruida164 > "$tmp/salida" 2>&1 || { cat "$tmp/salida"; echo "✗ restore-editorial.sh sobre la 164 con un dump de la 161 falló"; exit 1; }
igual "dump de la 161: regla a NULL se conserva, regla completa entra (con peso nuevo), los nuevos con la suya" \
    "$(estado164)" "nuevo=Nuevo/extensiva/suma/-,paro=Paro 161/intensiva/media_ponderada/peso_nuevo,peso_nuevo=Peso nuevo/extensiva/suma/-,pib=PIB 161/extensiva/suma/-"

echo "→ restore.sh: restaurar al lado e intercambiar"
q datamaps "CREATE DATABASE copia" >/dev/null
printf '%s\n' "CREATE TABLE public.schema_migrations (version bigint PRIMARY KEY, dirty boolean NOT NULL);" \
    "INSERT INTO public.schema_migrations VALUES (157, false);" \
    "CREATE TABLE public.t (id int PRIMARY KEY); INSERT INTO public.t SELECT generate_series(1, 3);" | sql copia
docker exec "$pg" pg_dump -U datamaps -d copia -Fc > "$tmp/copia.dump"
q copia "INSERT INTO public.t VALUES (4)" >/dev/null   # la «vieja» tiene 4 filas; el dump, 3
script restore.sh "$tmp/copia.dump" copia --forzar-produccion > "$tmp/salida" 2>&1 || { cat "$tmp/salida"; echo "✗ restore.sh falló"; exit 1; }
igual "copia es la restaurada" "$(q copia 'SELECT count(*) FROM public.t')" 3
igual "la vieja queda en copia_anterior, sin copia_nueva" \
    "$(q copia_anterior 'SELECT count(*) FROM public.t')/$(q postgres "SELECT count(*) FROM pg_database WHERE datname = 'copia_nueva'")" "4/0"
igual "copia_anterior admite conexiones (para mirarla o borrarla)" "$(q postgres "SELECT datallowconn FROM pg_database WHERE datname = 'copia_anterior'")" t
q copia "INSERT INTO public.t VALUES (5)" >/dev/null
rc=0; script restore.sh "$tmp/copia.dump" copia --forzar-produccion > "$tmp/salida" 2>&1 || rc=$?
igual "con una copia_anterior de antes, no empieza" "$([[ $rc -ne 0 ]] && grep -q 'ya existe copia_anterior' "$tmp/salida" && echo sí)/$(q copia 'SELECT count(*) FROM public.t')" "sí/4"
q postgres "DROP DATABASE copia_anterior" >/dev/null
head -c 600 "$tmp/copia.dump" > "$tmp/rota.dump"
rc=0; script restore.sh "$tmp/rota.dump" copia --forzar-produccion > "$tmp/salida" 2>&1 || rc=$?
igual "si el pg_restore falla, copia sigue intacta y no hay _anterior" \
    "$([[ $rc -ne 0 ]] && echo falla)/$(q copia 'SELECT count(*) FROM public.t')/$(q postgres "SELECT count(*) FROM pg_database WHERE datname = 'copia_anterior'")" "falla/4/0"

[[ $fallos -eq 0 ]] || { echo "✗ restauracion_pg_test"; exit 1; }
echo "✓ restore-editorial.sh no vacía la ingesta y aplica todo o nada; restore.sh intercambia sin borrar"
