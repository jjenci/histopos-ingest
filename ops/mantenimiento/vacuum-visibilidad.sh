#!/usr/bin/env bash
# Tablas con el mapa de visibilidad vacío y un VACUUM (ANALYZE) prudente, de una en una.
#
#   ops/mantenimiento/vacuum-visibilidad.sh                       # lista (no toca nada)
#   ops/mantenimiento/vacuum-visibilidad.sh --aplicar <esquema.tabla>
#
# - Sin argumentos SOLO lista las tablas de más de $UMBRAL_MB MB (defecto 20) con
#   relallvisible < 50 % de relpages, de la más pequeña a la más grande, con su tamaño.
#   Son las que leen el heap en cada index-only scan: típicamente las cargadas de una vez
#   (inserciones sin filas muertas, que el autovacuum no repasa) o restauradas con un
#   ANALYZE solo (restore.sh antes de la fase 7).
# - --aplicar pasa UNA tabla: VACUUM (ANALYZE), nunca FULL (no reescribe ni bloquea
#   lecturas ni escrituras; toma SHARE UPDATE EXCLUSIVE, que solo choca con DDL, índices
#   y otro VACUUM). Con lock_timeout 10 s, vacuum_cost_delay 2 ms y vacuum_cost_limit 2000
#   (frenado para no comerse el disco de la web).
#   · No arranca si hay sesiones esperando un bloqueo (pg_stat_activity, wait_event_type
#     = 'Lock') ni si ya hay otro vacuum-visibilidad en marcha.
#   · Mientras corre, cada $INTERVALO s (defecto 5) mira si alguna sesión espera por
#     culpa suya (pg_blocking_pids) y, si la hay, lo cancela con pg_cancel_backend: un
#     ALTER TABLE o una migración no se quedan en cola detrás del VACUUM. Repetirlo
#     después es seguro (lo hecho se queda hecho).
#   · El nombre se valida dos veces: forma esquema.tabla en minúsculas y existencia en
#     el catálogo; lo que llega al VACUUM es el identificador que devuelve el catálogo
#     (format('%I.%I')), nunca el texto del argumento.
#   Orden recomendado: la lista primero, luego de la más pequeña a la más grande,
#   mirando la lista otra vez entre una y otra.
# - Como los scripts de ops/backup/: psql dentro del contenedor de la BD por el socket
#   local (sin leer .env ni credenciales). DB_CONTAINER (datamaps-db), DB_USER (datamaps)
#   y DB_NAME (datamaps) se cambian por el entorno.
set -Eeuo pipefail
: "${DB_CONTAINER:=datamaps-db}"
: "${DB_USER:=datamaps}"
: "${DB_NAME:=datamaps}"
: "${UMBRAL_MB:=20}"
: "${INTERVALO:=5}"
APP=vacuum-visibilidad

uso() { sed -n '2,31p' "$0"; exit 2; }
morir() { echo "✗ $*" >&2; exit 1; }
[[ "$UMBRAL_MB" =~ ^[0-9]+$ ]] || morir "UMBRAL_MB debe ser un entero"
[[ "$INTERVALO" =~ ^[0-9]+$ && "$INTERVALO" -gt 0 ]] || morir "INTERVALO debe ser un entero positivo"

psql_bd() { docker exec -i "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -X -q -v ON_ERROR_STOP=1 "$@"; }
q() { psql_bd -At -c "$1" < /dev/null; }

listar() {
    psql_bd -P footer=off -c "
SELECT format('%I.%I', n.nspname, c.relname) AS tabla,
       pg_size_pretty(pg_total_relation_size(c.oid)) AS tamano,
       c.relpages AS paginas,
       c.relallvisible AS visibles,
       round(100.0 * c.relallvisible / c.relpages, 1) AS pct_visible
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind IN ('r', 'm')
   AND n.nspname NOT IN ('pg_catalog', 'information_schema')
   AND n.nspname !~ '^pg_toast'
   AND pg_total_relation_size(c.oid) > $UMBRAL_MB::bigint * 1024 * 1024
   AND c.relpages > 0
   AND c.relallvisible < 0.5 * c.relpages
 ORDER BY pg_total_relation_size(c.oid), 1" < /dev/null
}

esperas_de_lock() { q "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"; }
# Sesiones que esperan un bloqueo detrás de nuestro VACUUM.
bloqueadas_por_mi() {
    q "SELECT count(*) FROM pg_stat_activity w
        WHERE w.wait_event_type = 'Lock'
          AND EXISTS (SELECT 1 FROM pg_stat_activity v
                       WHERE v.application_name = '$APP'
                         AND v.pid = ANY (pg_blocking_pids(w.pid)))"
}

aplicar() {
    local arg=$1 ident antes despues inicio pid rc=0 cancelado=0
    [[ "$arg" =~ ^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$ ]] \
        || morir "«$arg» no tiene la forma esquema.tabla (minúsculas, dígitos y _)"
    # Variable de psql (:'t' la cita como literal), por stdin: -c no interpola variables.
    ident=$(psql_bd -At -v t="$arg" <<'SQL'
SELECT format('%I.%I', n.nspname, c.relname)
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = split_part(:'t', '.', 1)
   AND c.relname = split_part(:'t', '.', 2)
   AND c.relkind IN ('r', 'm');
SQL
)
    [[ -n "$ident" ]] || morir "$arg no es una tabla de $DB_NAME"
    [[ $(q "SELECT count(*) FROM pg_stat_activity WHERE application_name = '$APP'") == 0 ]] \
        || morir "ya hay un $APP en marcha; no arranco otro"
    local n; n=$(esperas_de_lock)
    [[ "$n" == 0 ]] || morir "hay $n sesión(es) esperando un bloqueo; no arranco (repite más tarde)"

    antes=$(q "SELECT relallvisible || '/' || relpages FROM pg_class WHERE oid = '$ident'::regclass")
    echo "→ VACUUM (ANALYZE) $ident · visibles/páginas antes: $antes"
    inicio=$(date +%s)
    psql_bd <<SQL &
SET application_name = '$APP';
SET lock_timeout = '10s';
SET statement_timeout = 0;
SET vacuum_cost_delay = '2ms';
SET vacuum_cost_limit = 2000;
VACUUM (ANALYZE) $ident;
SQL
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
        sleep "$INTERVALO"
        kill -0 "$pid" 2>/dev/null || break
        if [[ $cancelado == 0 && $(bloqueadas_por_mi) != 0 ]]; then
            echo "  hay sesiones esperando detrás del VACUUM: lo cancelo" >&2
            q "SELECT pg_cancel_backend(pid) FROM pg_stat_activity
                WHERE application_name = '$APP' AND pid <> pg_backend_pid()" >/dev/null
            cancelado=1
        fi
    done
    wait "$pid" || rc=$?
    despues=$(q "SELECT relallvisible || '/' || relpages FROM pg_class WHERE oid = '$ident'::regclass")
    if [[ $cancelado == 1 ]]; then
        morir "cancelado tras $(( $(date +%s) - inicio )) s para no bloquear a otras sesiones (visibles/páginas: $despues); repítelo más tarde"
    fi
    [[ $rc == 0 ]] || morir "VACUUM falló (código $rc) tras $(( $(date +%s) - inicio )) s; ¿lock_timeout? repítelo más tarde"
    echo "✓ $ident en $(( $(date +%s) - inicio )) s · visibles/páginas después: $despues"
}

case "${1:-}" in
    "") listar ;;
    --aplicar) [[ $# -eq 2 ]] || uso; aplicar "$2" ;;
    -h|--help) uso ;;
    *) echo "opción desconocida: $1" >&2; uso ;;
esac
