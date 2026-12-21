#!/usr/bin/env bash
# Levanta una BD de DataMaps desde cero hasta la última migración y un estado mínimo
# útil (catálogo + geometrías de España). Reentrante: sobre una BD ya inicializada
# solo aplica las migraciones que falten (paso 4) y para; con --repasar sigue y repasa
# catálogo y geometrías (pasos 5-8).
#
# Secuencia:
#   0. comprueba la conexión y el estado de schema_migrations
#   1. exige una BD vacía (solo se toleran los objetos de las extensiones)
#   2. carga db/baseline/{esquema,privilegios,semillas,refrescar_matviews}.sql   (versión VERSION;
#      privilegios.sql solo existe en los baseline generados con GRANT, desde la 148)
#   3. migrate force VERSION
#   4. migrate up                                                      (VERSION+1 … última)
#   5. catalog-load            (el CSV del repo manda sobre las semillas), destacadas-load y
#                              traduccion-load
#   6. ingest-geo              (CCAA, provincias, municipios; --ci usa la copia local de es-atlas)
#   7. catalogo-refrescar, adapters-sync, meta-sync --dry-run
#   8. resumen y pasos opcionales
#
# Uso:
#   db/bootstrap.sh [--ci] [--solo-esquema] [--hasta N] [--repasar]
#     --ci            sin red: ingest-geo lee ingest/tests/fixtures/esatlas
#     --solo-esquema  para tras el paso 4 (una BD para probar la web sin datos)
#     --hasta N       para tras el paso N (0-8)
#     --repasar       sobre una BD ya inicializada, sigue tras el paso 4 (catálogo y geo)
#
# Variables (los valores por defecto son los del compose de este repo):
#   DATABASE_URL  obligatoria: la BD destino. PSQL, MIGRATE e INGEST apuntan a ella.
#   PSQL          cómo invocar psql     (defecto: docker exec -i datamaps-db psql "$DATABASE_URL",
#                 es decir, el cliente del contenedor de la BD conectando a DATABASE_URL por la
#                 red datamaps_net). Si lo das tú, tiene que apuntar a la misma BD: el paso 0
#                 compara current_database() con la de DATABASE_URL.
#   MIGRATE       cómo invocar migrate  (defecto: docker compose run --rm -T migrate)
#   INGEST        cómo invocar el CLI   (defecto: docker compose run --rm -T ingest python -m datamaps_ingest.cli)
#   ESATLAS_DIR   con --ci, dónde están los TopoJSON (defecto: /app/tests/fixtures/esatlas en contenedor)
# En CI: PSQL=psql MIGRATE="migrate -path db/migrations -database $DATABASE_URL" INGEST="python -m datamaps_ingest.cli"
set -euo pipefail
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
cd "$RAIZ"

ci=0; hasta=99; repasar=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --ci) ci=1 ;;
        --solo-esquema) hasta=4 ;;
        --hasta) [[ "${2:-}" =~ ^[0-8]$ ]] || { echo "--hasta N: N entre 0 y 8" >&2; exit 2; }; hasta=$2; shift ;;
        --repasar) repasar=1 ;;
        -h|--help) sed -n '2,36p' "$0"; exit 0 ;;
        *) echo "opción desconocida: $1" >&2; exit 2 ;;
    esac
    shift
done

: "${DATABASE_URL:?Define DATABASE_URL (la BD destino)}"
: "${PSQL:=docker exec -i datamaps-db psql $DATABASE_URL}"
: "${MIGRATE:=docker compose run --rm -T migrate}"
: "${INGEST:=docker compose run --rm -T ingest python -m datamaps_ingest.cli}"
PSQL_VISTO=${PSQL//"$DATABASE_URL"/'$DATABASE_URL'}   # para los mensajes: sin la contraseña

# Con --ci, ingest-geo lee la copia local de es-atlas. Si el CLI corre en un contenedor
# (docker …), la ruta es la del volumen /app; si corre en el host (CI), la del checkout.
if [[ -z "${ESATLAS_DIR:-}" ]]; then
    case "$INGEST" in
        docker*) ESATLAS_DIR=/app/tests/fixtures/esatlas ;;
        *)       ESATLAS_DIR=$RAIZ/ingest/tests/fixtures/esatlas ;;
    esac
fi

BASELINE=$RAIZ/db/baseline
VERSION=$(tr -d '[:space:]' < "$BASELINE/VERSION")
ULTIMA=$(ls "$RAIZ"/db/migrations/*.up.sql | sed -E 's#.*/0*([0-9]+)_.*#\1#' | sort -n | tail -1)

rojo() { printf '\n\033[31m✗ %s\033[0m\n' "$*" >&2; }
paso() { printf '\n\033[1m[%s/8] %s\033[0m\n' "$1" "$2"; }
q() { $PSQL -X -q -At -v ON_ERROR_STOP=1 -c "$1" < /dev/null; }
fichero() { $PSQL -X -q -v ON_ERROR_STOP=1 "$@"; }  # el fichero entra por stdin del llamador
exige() {  # exige "<sql que devuelve t/f>" "mensaje si falla"
    local r; r=$(q "SELECT CASE WHEN ($1) THEN 't' ELSE 'f' END")
    [[ "$r" == "t" ]] || { rojo "$2"; exit 1; }
}
version_migrate() {  # «143» o «143 (dirty)» o «nil»
    $MIGRATE version 2>&1 | tail -1 | sed -E 's/^error: //'
}

# ── 0. Conexión y estado ─────────────────────────────────────────────────────
paso 0 "Conexión y estado de schema_migrations"
pgv=$(q "SELECT current_setting('server_version_num')::int / 10000") || { rojo "No conecto con la BD (PSQL=$PSQL_VISTO)"; exit 1; }
[[ "$pgv" -ge 16 ]] || { rojo "Postgres $pgv: el proyecto exige 16 (postgis/postgis:16-3.5)"; exit 1; }
# PSQL tiene que hablar con la misma BD que MIGRATE e INGEST (que usan DATABASE_URL): si no,
# las comprobaciones leerían otra BD (la de dev) y se saltarían pasos.
bd_url=${DATABASE_URL#*://}; bd_url=${bd_url#*@}
[[ "$bd_url" == */* ]] && bd_url=${bd_url#*/} || bd_url=""
bd_url=${bd_url%%\?*}
bd_psql=$(q "SELECT current_database()")
if [[ -n "$bd_url" && "$bd_psql" != "$bd_url" ]]; then
    rojo "PSQL habla con la BD «$bd_psql» y DATABASE_URL apunta a «$bd_url»: PSQL, MIGRATE e INGEST tienen que ir a la misma BD (PSQL=$PSQL_VISTO)."
    exit 1
fi
echo "   Postgres $pgv · BD $bd_psql en $(q "SELECT coalesce(host(inet_server_addr()), 'socket local') || ':' || current_setting('port')") · baseline $VERSION · última migración del repo $ULTIMA"
desde=1
if [[ $(q "SELECT to_regclass('public.schema_migrations') IS NOT NULL") == "t" ]]; then
    estado=$(q "SELECT version || ' ' || dirty FROM schema_migrations")
    v=${estado% *}; dirty=${estado#* }
    if [[ "$dirty" == "true" ]]; then
        rojo "schema_migrations está sucia en la v$v: revisa qué falló y resuélvelo a mano (migrate force $v tras arreglarlo)."
        exit 1
    elif [[ "$v" -lt "$VERSION" ]]; then
        rojo "La BD está en la v$v, por debajo del baseline ($VERSION). No se mezcla un baseline con migraciones a medias:
   o aplicas migraciones a mano hasta la $VERSION, o partes de una BD vacía."
        exit 1
    else
        desde=4
        if [[ $repasar -eq 1 ]]; then
            echo "   BD ya inicializada en la v$v: salto a las migraciones pendientes (paso 4) y repaso catálogo y geometrías (--repasar)."
        else
            echo "   BD ya inicializada en la v$v: solo aplico las migraciones pendientes (paso 4). Para repasar catálogo y geometrías, --repasar."
            [[ $hasta -le 4 ]] || hasta=4
        fi
    fi
fi
[[ $hasta -ge 1 ]] || exit 0

# ── 1. BD vacía de verdad ────────────────────────────────────────────────────
if [[ $desde -le 1 ]]; then
    paso 1 "La BD tiene que estar vacía"
    # Se toleran las tablas que pertenecen a una extensión (spatial_ref_sys, tiger.*…):
    # la imagen postgis las crea al inicializar.
    sobran=$(q "SELECT string_agg(n.nspname || '.' || c.relname, ', ' ORDER BY 1)
                  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE c.relkind IN ('r', 'p', 'm', 'v')
                   AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e')")
    if [[ -n "$sobran" ]]; then
        rojo "La BD no está vacía: $sobran
   bootstrap solo inicializa BD nuevas. Para una BD existente, usa migrate up o restaura una copia (docs/operacion-bd.md)."
        exit 1
    fi
    echo "   vacía ✓"
fi
[[ $hasta -ge 2 ]] || exit 0

# ── 2. Baseline ──────────────────────────────────────────────────────────────
if [[ $desde -le 2 ]]; then
    paso 2 "Cargar el baseline (esquema + semillas + vistas) de la v$VERSION"
    fichero -1 -f - < "$BASELINE/esquema.sql"
    if [[ -f "$BASELINE/privilegios.sql" ]]; then
        fichero -1 -f - < "$BASELINE/privilegios.sql"
    fi
    fichero -1 -f - < "$BASELINE/semillas.sql"
    fichero -f - < "$BASELINE/refrescar_matviews.sql"
    exige "(SELECT count(*) FROM pg_extension WHERE extname IN ('postgis','btree_gist','pg_trgm','pgcrypto','pg_stat_statements')) = 5" \
          "Faltan extensiones tras cargar el esquema"
    exige "to_regclass('geo.entidad_poblacion') IS NOT NULL" "El esquema no trae geo.entidad_poblacion (la tabla de la 081/109)"
    exige "(SELECT count(*) FROM raw.raw_sources) > 0 AND (SELECT count(*) FROM ops.comando) > 0" "Las semillas no han cargado"
    exige "NOT EXISTS (SELECT 1 FROM pg_matviews WHERE NOT ispopulated)" "Hay vistas materializadas sin poblar"
    echo "   esquema, $(q "SELECT count(*) FROM raw.raw_sources") fuentes, $(q "SELECT count(*) FROM ops.comando") comandos, $(q "SELECT count(*) FROM pg_matviews") vistas ✓"
fi
[[ $hasta -ge 3 ]] || exit 0

# ── 3. Marcar la versión ─────────────────────────────────────────────────────
if [[ $desde -le 3 ]]; then
    paso 3 "migrate force $VERSION"
    $MIGRATE force "$VERSION" < /dev/null
    v=$(version_migrate)
    [[ "$v" == "$VERSION" ]] || { rojo "migrate version devuelve «$v», se esperaba $VERSION"; exit 1; }
    echo "   schema_migrations = $VERSION ✓"
fi
[[ $hasta -ge 4 ]] || exit 0

# ── 4. Migraciones por encima del baseline ───────────────────────────────────
paso 4 "migrate up (${v:-$VERSION} → $ULTIMA)"
if ! $MIGRATE up < /dev/null; then
    v=$(version_migrate)
    rojo "migrate up ha fallado (estado: $v). Si la migración que aborta lee datos que solo carga la ingesta,
   viola la regla del baseline (db/baseline/README.md): DDL y semillas de catálogo sí; asertos sobre datos ingeridos, no.
   Sobre una BD vacía esos datos no existen. Muévelos a un comando del CLI o a scripts/verify_*.sql."
    exit 1
fi
v=$(version_migrate)
[[ "$v" == "$ULTIMA" ]] || { rojo "Tras migrate up la versión es «$v» y el repo llega a la $ULTIMA"; exit 1; }
echo "   schema_migrations = $ULTIMA ✓"
# BD nueva: las vistas materializadas que una migración crea WITH NO DATA (187: geo.eje_cartografia)
# se pueblan ya (vacías, al instante), para que la web pueda leerlas sin esperar a la ingesta.
if [[ $desde -le 2 ]]; then
    for mv in $(q "SELECT schemaname || '.' || matviewname FROM pg_matviews WHERE NOT ispopulated"); do
        q "REFRESH MATERIALIZED VIEW $mv"
    done
    exige "NOT EXISTS (SELECT 1 FROM pg_matviews WHERE NOT ispopulated)" "Hay vistas materializadas sin poblar tras las migraciones"
fi
[[ $hasta -ge 5 ]] || exit 0

# ── 5. Catálogo de fuentes ───────────────────────────────────────────────────
paso 5 "catalog-load, destacadas-load y traduccion-load (CSV del repo → BD)"
$INGEST catalog-load < /dev/null
for s in ign_cnig_lineas_limite mir_infoelectoral_resultados ine_cartografia_seccionado; do
    exige "EXISTS (SELECT 1 FROM raw.raw_sources WHERE source_id = '$s')" "catalog-load no ha dado de alta $s"
done
echo "   $(q "SELECT count(*) FROM raw.raw_sources") fuentes ✓"
# Los atajos del selector (163): el CSV es su único dueño, la migración no siembra filas.
$INGEST destacadas-load < /dev/null
exige "(SELECT count(*) FROM indicadores.expresion_destacada) > 0" "destacadas-load no ha cargado los atajos"
echo "   $(q "SELECT count(*) FROM indicadores.expresion_destacada") expresiones destacadas ✓"
$INGEST traduccion-load < /dev/null
[[ $hasta -ge 6 ]] || exit 0

# ── 6. Geometrías de España ──────────────────────────────────────────────────
paso 6 "ingest-geo (CCAA, provincias, municipios)"
if [[ $ci -eq 1 ]]; then
    $INGEST ingest-geo --desde-dir "$ESATLAS_DIR" < /dev/null
else
    $INGEST ingest-geo < /dev/null
fi
exige "(SELECT count(*) FROM geo.comunidad_autonoma WHERE geom IS NOT NULL) >= 19" "Menos de 19 CCAA con geometría"
exige "(SELECT count(*) FROM geo.provincia WHERE geom IS NOT NULL) = 52" "No hay 52 provincias con geometría"
exige "(SELECT count(*) FROM geo.municipio WHERE geom IS NOT NULL) >= 8100" "Menos de 8.100 municipios con geometría"
echo "   $(q "SELECT count(*) FROM geo.comunidad_autonoma") CCAA, $(q "SELECT count(*) FROM geo.provincia") provincias, $(q "SELECT count(*) FROM geo.municipio") municipios ✓"
[[ $hasta -ge 7 ]] || exit 0

# ── 7. Catálogo de la app ────────────────────────────────────────────────────
paso 7 "catalogo-refrescar, adapters-sync, meta-sync --dry-run"
$INGEST catalogo-refrescar < /dev/null
$INGEST adapters-sync < /dev/null
if ! $INGEST meta-sync --dry-run < /dev/null; then
    echo "   aviso: meta.campo no cuadra con el esquema (meta-sync --dry-run sale 1). Ejecuta meta-sync para alinearlo." >&2
fi
[[ $hasta -ge 8 ]] || exit 0

# ── 8. Resumen ───────────────────────────────────────────────────────────────
paso 8 "Resumen"
cat <<FIN
   Esquema en la v$(q "SELECT version FROM schema_migrations") · $(q "SELECT count(*) FROM raw.raw_sources") fuentes · $(q "SELECT count(*) FROM indicadores.indicador") indicadores · $(q "SELECT count(*) FROM geo.municipio") municipios.
   Estado mínimo listo: la web arranca y pinta España sin datos.

   Pasos opcionales (duración orientativa; detalle en docs/operacion-bd.md):
     ingest-seccionado                         INE, 65 MB, ~10 min
     worldgeo/scripts/push_a_datamaps.sh …     mundo ADM0/ADM1+, minutos por nivel (proyecto worldgeo)
     psql -f scripts/sembrar_jurisdicciones.sql + elecciones-fuentes-load + colores-partido-load   tras el mundo, segundos
     psql -f scripts/sembrar_ambito_cartografia.sql   tras el mundo, segundos (cartografía de España, 167)
     niveles-refrescar + niveles-load + traduccion-load   tras el mundo, ~2 min (niveles por cartografía, 169)
     resoluciones-refrescar                    tras el mundo y el seccionado, ~38 min, 7,4 GB (170; GEOS ≥ 3.12.3)
     series-ingest --source ine_datos_abiertos API, 5-20 min por fuente
     ingest-23j / ingest-all-congreso          mirror, 10 min / 1-2 h (tras el seccionado)
     ingest-nomenclator --zip … / ingest-asentamientos --fuente …   CNIG manual, WDQS, Pleiades, Overpass
     hist-ohm-sync, hist-relaciones-load, hist-reparto   Overpass 43 MB, ~40 + 24 min (tras el mundo)
   Lo que ninguna ingesta recupera (analysis.*, ediciones de /admin, ops, audit_log) sale de una copia: ops/backup/restore-editorial.sh
FIN
