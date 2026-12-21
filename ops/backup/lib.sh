#!/usr/bin/env bash
# Funciones comunes de los scripts de copia (backup.sh, restore.sh, drill.sh…).
# Se carga con `source "$(dirname "$0")/lib.sh"`. Lee la configuración de
# $DATAMAPS_BACKUP_ENV (defecto ~/.config/datamaps-backup.env; ver datamaps-backup.env.example)
# y cualquier variable ya puesta en el entorno manda sobre el fichero.

cargar_config() {
    local fichero=${DATAMAPS_BACKUP_ENV:-$HOME/.config/datamaps-backup.env} linea clave valor
    if [[ -f "$fichero" ]]; then
        # Formato KEY=valor, como el EnvironmentFile de systemd: los comentarios van en su
        # propia línea. Por si acaso, aquí se recorta además un « # …» final y los espacios
        # (un valor entre comillas se toma tal cual, sin las comillas).
        while IFS= read -r linea || [[ -n "$linea" ]]; do
            [[ "$linea" =~ ^[[:space:]]*(#|$) ]] && continue
            [[ "$linea" == *=* ]] || continue
            clave=${linea%%=*}; valor=${linea#*=}
            clave=${clave//[[:space:]]/}
            [[ "$clave" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
            valor=${valor#"${valor%%[![:space:]]*}"}             # espacios iniciales
            if [[ "$valor" =~ ^\"([^\"]*)\" ]] || [[ "$valor" =~ ^\'([^\']*)\' ]]; then
                valor=${BASH_REMATCH[1]}
            else
                [[ "$valor" == \#* ]] && valor=""                 # «CLAVE= # comentario»
                valor=${valor%%[[:space:]]#*}                      # « # comentario» final
                valor=${valor%"${valor##*[![:space:]]}"}           # espacios finales
            fi
            # Solo rellena lo que no venga del entorno.
            [[ -z "${!clave:-}" ]] && printf -v "$clave" '%s' "$valor" && export "$clave"
        done < "$fichero"
    fi
    : "${DB_CONTAINER:=datamaps-db}"
    : "${DB_USER:=datamaps}"
    : "${DB_NAME:=datamaps}"
    : "${BACKUP_DIR:=$HOME/backups/datamaps}"
    : "${REMOTE=copias:}"             # remoto rclone (crypt sobre B2); vacío = sin subir
    : "${RAW_LAKE_DIR:=}"             # directorio raw/ del volumen ingest_cache; vacío = no se copia
    : "${HC_URL:=}"                   # URL del check de healthchecks.io; vacío = sin avisos
    : "${RETENER_DIARIAS:=7}"
    : "${RETENER_SEMANALES:=4}"
    : "${RETENER_EDITORIALES:=30}"
    : "${RETENER_RAW_BORRADOS_DIAS:=30}"
    : "${RCLONE:=rclone}"
    : "${RESTORE_JOBS:=2}"
    REMOTE=${REMOTE%/}
    mkdir -p "$BACKUP_DIR"
}

log() { printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$BACKUP_DIR/backup.log" >&2; }
# morir avisa a healthchecks solo si este script abrió el ping (hc start): un restore.sh
# lanzado a mano no debe marcar como caída la copia diaria.
morir() { log "✗ $*"; [[ -n "${HC_ABIERTO:-}" ]] && hc fail "$*"; exit 1; }

# healthchecks.io: /start al empezar, nada (éxito) o /fail al terminar. Nunca tumba el script.
hc() {  # hc start|ok|fail [texto]
    [[ -z "$HC_URL" ]] && return 0
    local url=$HC_URL
    case "$1" in start) url="$HC_URL/start"; HC_ABIERTO=1 ;; fail) url="$HC_URL/fail" ;; esac
    curl -fsS -m 10 --retry 3 -o /dev/null --data-raw "${2:-}" "$url" || true
}

# Un solo cerrojo para backup.sh y drill.sh: el drill del primer domingo (04:30) no
# arranca mientras la copia de las 03:30 siga subiendo, y al revés.
cerrojo() {  # cerrojo <segundos de espera> <quién>
    exec 9> "$BACKUP_DIR/.lock"
    flock -w "$1" 9 || morir "$2: el cerrojo $BACKUP_DIR/.lock sigue tomado tras $1 s (¿copia o drill en marcha?)"
}

# ¿El remoto es un crypt de rclone? (`listremotes --long` solo da nombre y tipo, sin secretos.)
es_crypt() {
    [[ "$REMOTE" == *:* ]] || return 1
    [[ "$($RCLONE listremotes --long 2>/dev/null | awk -v r="${REMOTE%%:*}:" '$1 == r {print $2}')" == crypt ]]
}

# pg_dump / psql dentro del contenedor de la BD (sin leer credenciales: socket local).
pg_dump_bd() { docker exec "$DB_CONTAINER" pg_dump -U "$DB_USER" "$@"; }
psql_bd()    { docker exec -i "$DB_CONTAINER" psql -U "$DB_USER" -X -q -v ON_ERROR_STOP=1 "$@"; }
q_bd()       { psql_bd -d "${2:-$DB_NAME}" -At -c "$1" < /dev/null; }

# Extensiones que usan las migraciones: el dump no debe arrastrar topology/tiger/fuzzystrmatch
# (los crea la imagen postgis y no existen en cualquier Postgres).
EXTENSIONES=(--extension=postgis --extension=btree_gist --extension=pg_trgm
             --extension=pgcrypto --extension=pg_stat_statements)

# Tablas irreproducibles: lo que ninguna ingesta recupera. Patrones de pg_dump -t.
# No están, a propósito, las tablas «editoriales» de hist.* (hist.linde_editorial, 154;
# las filas editoriales de hist.party/affiliation/party_position/party_ideology, 151-153):
# salen de catálogos versionados en el repo (ingest/catalogs/hist_*.csv) y se recargan con
# hist-lindes-load / scripts/load_wikidata_gobiernos.py.
# Sí están las decisiones humanas de identidad (160), que no tienen catálogo: las filas
# `revision_humana` de hist.equivalencia y las revisadas de staging.hist_identidad_propuesta.
# pg_dump -t no filtra filas: viaja la tabla entera y restore-editorial.sh solo usa esas.
# Una versión de la BD sin esas tablas no estorba: sin --strict-names, un -t sin coincidencia
# no es un error.
EDITORIAL=(-t 'analysis.*' -t 'ops.*' -t 'meta.*' -t 'public.audit_log*'
           -t geo.entidad_cambio -t raw.raw_license_evidence -t raw.raw_sources
           -t elections.partido -t elections.bloque -t elections.espectro
           -t indicadores.indicador
           -t hist.equivalencia -t staging.hist_identidad_propuesta)

# recuentos.json: la foto que se compara tras restaurar. Con un id de instantánea
# (foto_abrir), los recuentos se leen en ESA instantánea: la misma que vuelca
# pg_dump --snapshot, así que cuadran fila a fila aunque la cola o la app escriban a la vez.
recuentos_json() {  # recuentos_json [bd] [id de instantánea]
    local sql
    sql="SELECT json_build_object(
        'generado', now(), 'bd', current_database(),
        'schema_migrations', (SELECT version FROM schema_migrations),
        'encoding', (SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = current_database()),
        'lc_collate', (SELECT datcollate FROM pg_database WHERE datname = current_database()),
        'lc_ctype', (SELECT datctype FROM pg_database WHERE datname = current_database()),
        'tablas', (SELECT json_object_agg(t, n ORDER BY t) FROM (
            SELECT 'geo.municipio' t, count(*) n FROM geo.municipio UNION ALL
            SELECT 'geo.seccion_censal', count(*) FROM geo.seccion_censal UNION ALL
            SELECT 'geo.entidad', count(*) FROM geo.entidad UNION ALL
            SELECT 'geo.entidad_cambio', count(*) FROM geo.entidad_cambio UNION ALL
            SELECT 'geo.asentamiento', count(*) FROM geo.asentamiento UNION ALL
            SELECT 'world.country', count(*) FROM world.country UNION ALL
            SELECT 'world.admin_area', count(*) FROM world.admin_area UNION ALL
            SELECT 'hist.polity', count(*) FROM hist.polity UNION ALL
            SELECT 'hist.relation', count(*) FROM hist.relation UNION ALL
            SELECT 'indicadores.indicador', count(*) FROM indicadores.indicador UNION ALL
            SELECT 'indicadores.fuente_serie', count(*) FROM indicadores.fuente_serie UNION ALL
            SELECT 'indicadores.observacion', count(*) FROM indicadores.observacion UNION ALL
            SELECT 'indicadores.observacion_reparto', count(*) FROM indicadores.observacion_reparto UNION ALL
            SELECT 'elections.eleccion', count(*) FROM elections.eleccion UNION ALL
            SELECT 'elections.partido', count(*) FROM elections.partido UNION ALL
            SELECT 'elections.resultado_municipio', count(*) FROM elections.resultado_municipio UNION ALL
            SELECT 'elections.resultado_mesa', count(*) FROM elections.resultado_mesa UNION ALL
            SELECT 'raw.raw_sources', count(*) FROM raw.raw_sources UNION ALL
            SELECT 'raw.raw_snapshots', count(*) FROM raw.raw_snapshots UNION ALL
            SELECT 'raw.raw_license_evidence', count(*) FROM raw.raw_license_evidence UNION ALL
            SELECT 'analysis.saved_view', count(*) FROM analysis.saved_view UNION ALL
            SELECT 'analysis.escenario', count(*) FROM analysis.escenario UNION ALL
            SELECT 'analysis.escenario_version', count(*) FROM analysis.escenario_version UNION ALL
            SELECT 'ops.job', count(*) FROM ops.job UNION ALL
            SELECT 'public.audit_log', count(*) FROM public.audit_log UNION ALL
            SELECT 'public.entities', count(*) FROM public.entities) x),
        'bytes_por_esquema', (SELECT json_object_agg(s, b ORDER BY s) FROM (
            SELECT schemaname s, sum(pg_total_relation_size(schemaname||'.'||quote_ident(tablename))) b
              FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema','tiger','topology')
             GROUP BY 1) y))"
    if [[ -n "${2:-}" ]]; then
        psql_bd -d "${1:-$DB_NAME}" -At -c "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" \
            -c "SET TRANSACTION SNAPSHOT '$2'" -c "$sql" -c "COMMIT" < /dev/null
    else
        q_bd "$sql" "${1:-$DB_NAME}"
    fi
}

# Una instantánea exportada (pg_export_snapshot) que dura mientras la sesión de FOTO siga
# abierta: foto_abrir deja el id en FOTO_ID; foto_cerrar termina la transacción.
foto_abrir() {
    coproc FOTO { docker exec -i "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -X -q -At -v ON_ERROR_STOP=1 2>&1; }
    FOTO_PID_ABIERTA=$FOTO_PID
    printf '%s\n' "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;" "SELECT pg_export_snapshot();" 1>&"${FOTO[1]}"
    FOTO_ID=""
    IFS= read -r -t 120 FOTO_ID <&"${FOTO[0]}" || true
    [[ "$FOTO_ID" =~ ^[0-9A-F]+-[0-9A-F]+-[0-9]+$ ]] || morir "no consigo una instantánea exportada de $DB_NAME («$FOTO_ID»)"
}
foto_cerrar() {
    [[ -n "${FOTO_PID_ABIERTA:-}" ]] || return 0
    if [[ -n "${FOTO[1]:-}" ]]; then printf 'COMMIT;\n\\q\n' 1>&"${FOTO[1]}" 2>/dev/null || true; fi
    wait "$FOTO_PID_ABIERTA" 2>/dev/null || true
    FOTO_PID_ABIERTA=""
}

# Rotación en el remoto: conserva los N ficheros más recientes (por nombre, que lleva
# la fecha ISO) de un directorio que casen con un prefijo; borra el resto con sus
# compañeros .sha256/.json. Vale igual para un directorio local (rclone acepta rutas).
rotar() {  # rotar <dir remoto> <prefijo> <n>
    local dir=$1 prefijo=$2 n=$3 borrar f
    borrar=$($RCLONE lsf "$dir" --include "$prefijo*.dump" 2>/dev/null | sort | head -n -"$n" || true)
    for f in $borrar; do
        log "  rotación: borro $dir/$f"
        $RCLONE deletefile "$dir/$f"
        $RCLONE deletefile "$dir/$f.sha256" 2>/dev/null || true
        $RCLONE deletefile "$dir/${f%.dump}.json" 2>/dev/null || true
    done
}

# Rotación por antigüedad de subdirectorios con nombre de fecha (AAAA-MM-DD), como
# raw-lake-borrados/<fecha> que deja `rclone sync --backup-dir`: purga los de más de N días.
rotar_dias() {  # rotar_dias <dir remoto> <días> [hoy AAAA-MM-DD]
    local dir=$1 dias=$2 hoy=${3:-$(date +%F)} limite d
    limite=$(date -d "$hoy -$dias days" +%F)
    for d in $($RCLONE lsf "$dir" --dirs-only 2>/dev/null | sed 's#/$##' | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' || true); do
        if [[ "$d" < "$limite" ]]; then
            log "  rotación: purgo $dir/$d (más de $dias días)"
            $RCLONE purge "$dir/$d"
        fi
    done
}
