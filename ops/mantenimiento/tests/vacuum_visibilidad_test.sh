#!/usr/bin/env bash
# Prueba vacuum-visibilidad.sh contra un Postgres DE VERDAD, efímero: levanta su propio
# contenedor (PG_IMAGE, defecto postgis/postgis:16-3.5-alpine) y lo borra al acabar. Nunca
# toca datamaps-db. Sin docker, se salta.
#   - la lista saca una tabla grande con el mapa de visibilidad vacío y no una pequeña;
#   - --aplicar la deja con casi todo el heap visible y deja de salir en la lista;
#   - rechaza nombres con otra forma o que no están en el catálogo;
#   - no arranca si hay sesiones esperando un bloqueo;
#   - se cancela solo si una sesión se pone a esperar detrás del VACUUM.
# Uso: bash ops/mantenimiento/tests/vacuum_visibilidad_test.sh
#   PG_CONTENEDOR=<contenedor efímero ya levantado> reutiliza uno (usuario datamaps) en vez
#   de crear otro; se crean y borran en él las tablas public.vv_*. Nunca datamaps-db.
set -Eeuo pipefail
dir=$(cd "$(dirname "$0")/.." && pwd)
if ! docker info >/dev/null 2>&1; then echo "(sin docker: vacuum_visibilidad_test se salta)"; exit 0; fi
tmp=$(mktemp -d)
if [[ -n "${PG_CONTENEDOR:-}" ]]; then
    [[ "$PG_CONTENEDOR" != datamaps-db ]] || { echo "✗ PG_CONTENEDOR=datamaps-db: usa un Postgres efímero"; exit 1; }
    pg=$PG_CONTENEDOR
    trap 'docker exec "$pg" psql -U datamaps -X -q -d datamaps -c "DROP TABLE IF EXISTS public.vv_grande, public.vv_pequena" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
else
    pg=pg-vacuum-test-$$
    trap 'docker rm -f "$pg" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
    docker run -d --rm --name "$pg" -e POSTGRES_USER=datamaps -e POSTGRES_PASSWORD=efimera -e POSTGRES_DB=datamaps \
        "${PG_IMAGE:-postgis/postgis:16-3.5-alpine}" >/dev/null
fi
for _ in $(seq 300); do docker exec "$pg" pg_isready -q -h 127.0.0.1 -U datamaps && break; sleep 1; done
docker exec "$pg" pg_isready -q -h 127.0.0.1 -U datamaps || { echo "✗ el Postgres efímero no arranca"; exit 1; }

q() { docker exec "$pg" psql -U datamaps -X -At -v ON_ERROR_STOP=1 -d datamaps -c "$1" < /dev/null; }
script() { env -i PATH="$PATH" DB_CONTAINER="$pg" DB_USER=datamaps DB_NAME=datamaps INTERVALO=1 bash "$dir/vacuum-visibilidad.sh" "$@"; }
fallos=0
igual() { if [[ "$2" == "$3" ]]; then echo "  ✓ $1"; else echo "  ✗ $1: «$2» ≠ «$3»"; fallos=1; fi; }
contiene() { if grep -q -- "$3" <<<"$2"; then echo "  ✓ $1"; else echo "  ✗ $1: no aparece «$3» en «$2»"; fallos=1; fi; }
no_contiene() { if grep -q -- "$3" <<<"$2"; then echo "  ✗ $1: aparece «$3»"; fallos=1; else echo "  ✓ $1"; fi; }
# Una sesión de fondo con nombre, para poder cancelarla luego.
sesion() {  # sesion <nombre> <sql>
    docker exec -i "$pg" psql -U datamaps -X -q -d datamaps >/dev/null 2>&1 <<SQL &
SET application_name = '$1';
$2
SQL
}
cancelar() { q "SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE application_name = '$1'" >/dev/null; }

# Sin autovacuum en las tablas: si no, podría adelantarse y la prueba no vería nada.
q "DROP TABLE IF EXISTS public.vv_grande, public.vv_pequena" >/dev/null
q "CREATE TABLE public.vv_grande WITH (autovacuum_enabled = off) AS
     SELECT g AS id, repeat('x', 200) AS t FROM generate_series(1, 130000) g" >/dev/null
q "CREATE TABLE public.vv_pequena WITH (autovacuum_enabled = off) AS
     SELECT g AS id FROM generate_series(1, 1000) g" >/dev/null
q "ANALYZE public.vv_grande, public.vv_pequena" >/dev/null

echo "→ lista"
lista=$(script)
contiene "sale la tabla grande sin visibilidad" "$lista" "public.vv_grande"
no_contiene "no sale la pequeña" "$lista" "public.vv_pequena"

echo "→ nombres"
salida=$(script --aplicar 'public.vv_grande;select 1' 2>&1 || true)
contiene "rechaza la forma" "$salida" "no tiene la forma"
salida=$(script --aplicar public.no_existe 2>&1 || true)
contiene "rechaza la que no está en el catálogo" "$salida" "no es una tabla"
no_contiene "el script nunca pide FULL" "$(grep -v '^#' "$dir/vacuum-visibilidad.sh")" "FULL"

echo "→ no arranca con esperas de bloqueo"
sesion vv_dueno "BEGIN; LOCK public.vv_pequena IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(60);"
sleep 1
sesion vv_espera "SELECT count(*) FROM public.vv_pequena;"
sleep 1
salida=$(script --aplicar public.vv_grande 2>&1 || true)
contiene "se niega" "$salida" "esperando un bloqueo"
igual "y no ha tocado la tabla" "$(q "SELECT relallvisible FROM pg_class WHERE oid = 'public.vv_grande'::regclass")" 0
cancelar vv_dueno; sleep 1; cancelar vv_espera; sleep 1

echo "→ --aplicar"
salida=$(script --aplicar public.vv_grande 2>&1)
contiene "termina" "$salida" "✓ public.vv_grande"
igual "casi todo el heap visible (≥ 90 %)" \
    "$(q "SELECT relallvisible >= 0.9 * relpages AND relpages > 0 FROM pg_class WHERE oid = 'public.vv_grande'::regclass")" t
no_contiene "ya no sale en la lista" "$(script)" "public.vv_grande"

echo "→ se cancela si alguien espera detrás"
sesion vv_dueno "BEGIN; LOCK public.vv_grande IN SHARE MODE; SELECT pg_sleep(60);"
sleep 1
script --aplicar public.vv_grande > "$tmp/salida" 2>&1 &
pid=$!
sleep 2
sesion vv_ddl "SET lock_timeout = '30s'; BEGIN; LOCK public.vv_grande IN ACCESS EXCLUSIVE MODE; ROLLBACK;"
rc=0; wait "$pid" || rc=$?
igual "sale con error" "$rc" 1
contiene "dice que se ha cancelado" "$(cat "$tmp/salida")" "cancelado tras"
cancelar vv_dueno; sleep 1; cancelar vv_ddl

[[ $fallos -eq 0 ]] || { echo "✗ vacuum_visibilidad_test"; exit 1; }
echo "✓ vacuum_visibilidad_test"
