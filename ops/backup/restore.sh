#!/usr/bin/env bash
# Restaura un dump completo (-Fc) en OTRA base de datos del mismo Postgres y comprueba
# recuentos contra el recuentos.json del mismo día.
#
#   ops/backup/restore.sh <fichero.dump | --desde-remoto FECHA|ultimo> <bd_destino> [--forzar-produccion] [--simular]
#
# - --desde-remoto baja datamaps-FECHA.dump (+ .sha256 + .json) de $REMOTE/diarias (o
#   semanales) a $BACKUP_DIR/restaurar y verifica el sha256: así se prueba el camino
#   remoto → descifrado → fichero, que es lo que importa el día malo.
# - Crea <bd_destino> desde template0 con el encoding y la colación del origen (del
#   .json; si no hay, los del contenedor), copia el dump dentro del contenedor (pg_restore
#   -j necesita un fichero, no stdin), crea NOLOGIN los roles a los que el dump da
#   permisos y no existan (app_web…), y lo restaura con --exit-on-error, luego VACUUM ANALYZE.
# - Sobre $DB_NAME (producción) se niega salvo --forzar-produccion, y aun así solo con
#   datamaps-web, datamaps-web-prod y datamaps-worker parados. Las dos guardas se aplican
#   antes de tocar nada y en los dos modos (fichero y --desde-remoto).
# - Si <bd_destino> ya existe (solo con --forzar-produccion), no se toca hasta el final: el
#   dump va a <bd_destino>_nueva, se comprueba (versión y recuentos) y, si cuadra, las dos se
#   intercambian con ALTER DATABASE … RENAME en una transacción. La vieja queda como
#   <bd_destino>_anterior y se borra A MANO cuando la nueva esté comprobada. Si algo falla,
#   <bd_destino> sigue intacta y <bd_destino>_nueva queda para mirarla (la borra el siguiente
#   intento). Con una <bd_destino>_anterior de antes, no empieza.
# - --simular: comprueba argumentos y guardas, imprime el plan y sale sin tocar nada.
set -Eeuo pipefail
source "$(dirname "$0")/lib.sh"
cargar_config

uso() { sed -n '2,23p' "$0"; exit 2; }
# Todos los argumentos primero; las guardas, después y sobre el destino ya resuelto.
origen=""; fecha=""; destino=""; forzar=0; simular=0; posicionales=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --desde-remoto) [[ $# -ge 2 ]] || uso; origen=remoto; fecha=$2; shift ;;
        --forzar-produccion) forzar=1 ;;
        --simular) simular=1 ;;
        -h|--help) uso ;;
        -*) echo "opción desconocida: $1" >&2; uso ;;
        *) posicionales+=("$1") ;;
    esac
    shift
done
if [[ "$origen" == remoto ]]; then
    [[ ${#posicionales[@]} -eq 1 ]] || uso
    destino=${posicionales[0]}
else
    [[ ${#posicionales[@]} -eq 2 ]] || uso
    origen=${posicionales[0]}; destino=${posicionales[1]}
fi
[[ -n "$destino" && "$destino" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || morir "nombre de BD destino no válido: «$destino»"
# <destino>_anterior tiene que caber en los 63 bytes de un nombre de Postgres (truncado, el
# RENAME iría a otro nombre).
(( ${#destino} <= 54 )) || morir "«$destino» es demasiado largo: ${destino}_anterior pasaría de 63 caracteres"

# ── Guardas ───────────────────────────────────────────────────────────────────
if [[ "$destino" == "$DB_NAME" ]]; then
    [[ $forzar -eq 1 ]] || morir "no restauro sobre $DB_NAME sin --forzar-produccion (y con datamaps-web, datamaps-web-prod y datamaps-worker parados)"
    # Sin `docker ps` no se sabe qué corre: se falla cerrado.
    en_marcha=$(docker ps --format '{{.Names}}') || morir "docker ps falla: no puedo comprobar que web y worker estén parados"
    for c in datamaps-web datamaps-web-prod datamaps-worker; do
        if grep -qx "$c" <<<"$en_marcha"; then
            morir "$c sigue en marcha: párala antes de restaurar sobre producción"
        fi
    done
fi

if [[ $simular -eq 1 ]]; then
    if [[ "$origen" == remoto ]]; then
        echo "plan: bajar datamaps-$fecha.dump de ${REMOTE:-«REMOTE vacío»}/{diarias,semanales} y restaurarlo en $destino"
    else
        echo "plan: restaurar $origen en $destino"
    fi
    if [[ $forzar -eq 1 ]]; then
        echo "plan: si $destino existe, restaurar en ${destino}_nueva, comprobar y, si cuadra, intercambiar: $destino → ${destino}_anterior (se borra a mano), ${destino}_nueva → $destino"
    else
        echo "plan: si $destino existe, parar sin tocarla"
    fi
    echo "(--simular: no se ha tocado nada)"
    exit 0
fi

# Dónde se restaura: en la destino si no existe; si existe (con --forzar-produccion), al
# lado, y se intercambia al final. Se mira antes de bajar nada: la descarga es larga.
bd=$destino
if [[ $(q_bd "SELECT count(*) FROM pg_database WHERE datname = '$destino'" postgres) == 1 ]]; then
    [[ $forzar -eq 1 ]] || morir "la BD $destino ya existe; bórrala tú (DROP DATABASE $destino), elige otro nombre o usa --forzar-produccion (restaura al lado e intercambia)"
    [[ $(q_bd "SELECT count(*) FROM pg_database WHERE datname = '${destino}_anterior'" postgres) == 0 ]] \
        || morir "ya existe ${destino}_anterior, de un intercambio previo: bórrala a mano (DROP DATABASE ${destino}_anterior) cuando no la necesites"
    bd=${destino}_nueva
fi

# ── 1. El fichero ─────────────────────────────────────────────────────────────
inicio=$(date +%s)
if [[ "$origen" == remoto ]]; then
    [[ -n "$REMOTE" ]] || morir "REMOTE vacío"
    if [[ "$fecha" == "ultimo" ]]; then
        fecha=$($RCLONE lsf "$REMOTE/diarias" --include 'datamaps-*.dump' | sort | tail -1 | sed -E 's/^datamaps-(.*)\.dump$/\1/')
        [[ -n "$fecha" ]] || morir "no hay dumps en $REMOTE/diarias"
    fi
    mkdir -p "$BACKUP_DIR/restaurar"; cd "$BACKUP_DIR/restaurar"
    log "1. bajo datamaps-$fecha.* de $REMOTE"
    for d in diarias semanales; do
        if $RCLONE lsf "$REMOTE/$d" --include "datamaps-$fecha.dump" | grep -q .; then
            $RCLONE copy --include "datamaps-$fecha.*" "$REMOTE/$d" .
            break
        fi
    done
    dump=$BACKUP_DIR/restaurar/datamaps-$fecha.dump
    [[ -f "$dump" ]] || morir "datamaps-$fecha.dump no está en el remoto"
    sha256sum -c --quiet "$dump.sha256" || morir "sha256 incorrecto tras bajar $dump"
    log "   $(du -h "$dump" | cut -f1), sha256 ✓, $(( $(date +%s) - inicio )) s"
else
    dump=$(readlink -f "$origen")
    [[ -f "$dump" ]] || morir "no existe $dump"
    [[ -f "$dump.sha256" ]] && { (cd "$(dirname "$dump")" && sha256sum -c --quiet "$(basename "$dump").sha256") || morir "sha256 incorrecto de $dump"; }
fi
recuentos=${dump%.dump}.json

# ── 2. La BD destino ──────────────────────────────────────────────────────────
if [[ -f "$recuentos" ]]; then
    enc=$(jq -r .encoding "$recuentos"); col=$(jq -r .lc_collate "$recuentos"); cty=$(jq -r .lc_ctype "$recuentos")
else
    enc=$(q_bd "SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = current_database()" postgres)
    col=$(q_bd "SELECT datcollate FROM pg_database WHERE datname = current_database()" postgres)
    cty=$col
fi
log "2. CREATE DATABASE $bd (TEMPLATE template0, $enc, $col)"
if [[ "$bd" != "$destino" ]]; then
    # Una _nueva que quedó de un intento fallido es nuestra: se rehace.
    q_bd "DROP DATABASE IF EXISTS \"$bd\" WITH (FORCE)" postgres
fi
q_bd "CREATE DATABASE \"$bd\" TEMPLATE template0 ENCODING '$enc' LC_COLLATE '$col' LC_CTYPE '$cty'" postgres

# ── 3. pg_restore dentro del contenedor ───────────────────────────────────────
log "3. docker cp + pg_restore -j $RESTORE_JOBS --exit-on-error (puede tardar más de una hora)"
docker cp "$dump" "$DB_CONTAINER:/tmp/restaurar.dump"
limpiar() { docker exec "$DB_CONTAINER" rm -f /tmp/restaurar.dump /tmp/restaurar.acl; }
trap limpiar EXIT
# El dump trae los GRANT (backup.sh no usa --no-privileges): los roles a los que da
# permisos tienen que existir antes, o --exit-on-error corta al final. Son globales del
# clúster y no viajan en el dump; en el mismo Postgres ya están, en uno nuevo se crean
# NOLOGIN (el LOGIN y la contraseña de app_web se dan a mano: docs/rol-app-web.md).
docker exec "$DB_CONTAINER" sh -c "pg_restore -l /tmp/restaurar.dump | grep -E ' (ACL|DEFAULT ACL) ' > /tmp/restaurar.acl || true"
roles=$(docker exec "$DB_CONTAINER" sh -c "test -s /tmp/restaurar.acl && pg_restore -L /tmp/restaurar.acl -f - /tmp/restaurar.dump || true" \
        | grep -oE '(TO|FROM|FOR ROLE) "?[A-Za-z_][A-Za-z0-9_]*"?' | awk '{print $NF}' | tr -d '"' | grep -vx PUBLIC | sort -u || true)
for r in $roles; do
    if [[ $(q_bd "SELECT count(*) FROM pg_roles WHERE rolname = '$r'" postgres) == 0 ]]; then
        log "   rol $r no existe en este Postgres: lo creo NOLOGIN"
        q_bd "CREATE ROLE \"$r\" NOLOGIN" postgres
    fi
done
docker exec "$DB_CONTAINER" pg_restore -U "$DB_USER" -d "$bd" -j "$RESTORE_JOBS" \
    --no-owner --exit-on-error /tmp/restaurar.dump
# VACUUM ANALYZE y no solo ANALYZE: una BD recién restaurada tiene el mapa de visibilidad a
# cero (relallvisible = 0) y el autovacuum tarda en repasarla (son inserciones de una vez,
# sin filas muertas), así que los index-only scans leen el heap durante semanas (fase 7, A3:
# con --analyze-only se quedaron 17 tablas así en el PC). Tarda más que el ANALYZE solo,
# que eran 7 de los 71 min de la restauración del 2026-10-25: VACUUM lee el heap entero.
log "   restaurado en $(( $(date +%s) - inicio )) s; VACUUM ANALYZE (mapa de visibilidad y estadísticas)"
docker exec "$DB_CONTAINER" vacuumdb -U "$DB_USER" -d "$bd" --analyze -j "$RESTORE_JOBS" -q

# ── 4. Comprobación ───────────────────────────────────────────────────────────
version=$(q_bd "SELECT version || CASE WHEN dirty THEN ' (dirty)' ELSE '' END FROM schema_migrations" "$bd")
log "4. schema_migrations = $version"
rc=0
if [[ -f "$recuentos" ]]; then
    actual=$(recuentos_json "$bd")
    diff_tablas=$(jq -n --argjson a "$(jq .tablas "$recuentos")" --argjson b "$(jq .tablas <<<"$actual")" \
        '[$a | to_entries[] | select(.value != $b[.key]) | "\(.key): origen \(.value) ≠ restaurada \($b[.key])"] | .[]' -r)
    if [[ -n "$diff_tablas" ]]; then
        log "✗ recuentos distintos:"; echo "$diff_tablas" | sed 's/^/     /' | tee -a "$BACKUP_DIR/backup.log" >&2; rc=1
    else
        log "   recuentos iguales al origen ($(jq '.tablas | length' "$recuentos") tablas) ✓"
    fi
    [[ "$(jq -r .schema_migrations "$recuentos")" == "${version%% *}" ]] || { log "✗ versión distinta del origen ($(jq -r .schema_migrations "$recuentos"))"; rc=1; }
else
    log "   (sin recuentos.json: no comparo)"
fi
if [[ $rc -ne 0 ]]; then
    log "✗ restauración en $bd terminada en $(( $(date +%s) - inicio )) s con diferencias (ver arriba)"
    [[ "$bd" == "$destino" ]] || log "   no intercambio: $destino sigue como estaba; la restaurada queda en $bd para mirarla"
    exit $rc
fi

# ── 5. Intercambio (solo si se restauró al lado) ──────────────────────────────
if [[ "$bd" != "$destino" ]]; then
    anterior=${destino}_anterior
    log "5. intercambio: $destino → $anterior, $bd → $destino"
    # RENAME exige que nadie esté conectado a la vieja: se cierran las puertas, se cortan las
    # sesiones que queden (adminer, un ingest a mano…) y los dos RENAME van en una transacción.
    q_bd "ALTER DATABASE \"$destino\" WITH ALLOW_CONNECTIONS false" postgres
    for _ in $(seq 30); do
        [[ $(q_bd "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '$destino' AND pid <> pg_backend_pid()" postgres) == 0 ]] && break
        sleep 1
    done
    if ! psql_bd -d postgres -1 -c "ALTER DATABASE \"$destino\" RENAME TO \"$anterior\"" \
                                -c "ALTER DATABASE \"$bd\" RENAME TO \"$destino\"" < /dev/null; then
        q_bd "ALTER DATABASE \"$destino\" WITH ALLOW_CONNECTIONS true" postgres || true
        morir "el intercambio falló: $destino sigue como estaba y la restaurada queda en $bd"
    fi
    q_bd "ALTER DATABASE \"$anterior\" WITH ALLOW_CONNECTIONS true" postgres
    log "   la vieja queda en $anterior: bórrala a mano cuando la nueva esté comprobada (DROP DATABASE $anterior)"
fi
log "✓ restauración en $destino terminada en $(( $(date +%s) - inicio )) s"
