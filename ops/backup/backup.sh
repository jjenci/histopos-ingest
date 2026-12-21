#!/usr/bin/env bash
# Copia diaria de DataMaps: dump completo + dump editorial (lo irreproducible) + roles +
# recuentos, sha256, subida cifrada al remoto, rotación (7 diarias, 4 semanales, 30
# editoriales), espejo del raw lake, y aviso a healthchecks si algo falla.
#
# Lo lanza datamaps-backup.timer (03:30). A mano: ops/backup/backup.sh [--sin-raw-lake] [--local]
#   --local        no sube ni rota en el remoto (pruebas)
#   --sin-raw-lake salta el espejo del raw lake
# Configuración: ~/.config/datamaps-backup.env (ver datamaps-backup.env.example).
# Idempotente por día: si la completa de hoy ya existe con sha válido, no se repite.
set -Eeuo pipefail
umask 077   # dumps y globals (hashes de contraseñas de los roles): solo para el usuario
source "$(dirname "$0")/lib.sh"
cargar_config

local_solo=0; raw_lake=1
for a in "$@"; do
    case "$a" in
        --local) local_solo=1 ;;
        --sin-raw-lake) raw_lake=0 ;;
        *) echo "opción desconocida: $a" >&2; exit 2 ;;
    esac
done
[[ $local_solo -eq 1 || -n "$REMOTE" ]] || morir "REMOTE vacío: configura el remoto rclone o usa --local"

hc start
cerrojo 3600 backup   # el mismo que drill.sh: espera hasta 1 h si hay un drill en marcha

fallo() { hc fail "backup.sh falló en la línea $1: $(tail -n 20 "$BACKUP_DIR/backup.log")"; log "✗ copia FALLIDA"; }
trap 'fallo $LINENO' ERR
trap foto_cerrar EXIT
inicio=$(date +%s)
fecha=$(date +%F)
completa=datamaps-$fecha.dump
editorial=datamaps-editorial-$fecha.dump
log "── copia $fecha (contenedor $DB_CONTAINER, destino ${REMOTE:-solo local})"

# ── 0. Espacio: al menos 2× el último dump (o 12 GB si es la primera vez) ────────
ultimo=$(ls -S "$BACKUP_DIR"/datamaps-20*.dump 2>/dev/null | grep -v editorial | head -1 || true)
if [[ -n "$ultimo" ]]; then necesario=$(( $(stat -c %s "$ultimo") * 2 )); else necesario=$(( 12 * 1024 * 1024 * 1024 )); fi
libre=$(df --output=avail -B1 "$BACKUP_DIR" | tail -1)
(( libre > necesario )) || morir "disco: quedan $((libre/1024/1024/1024)) GB y hacen falta $((necesario/1024/1024/1024)) GB"

# ── 1. Dump completo ─────────────────────────────────────────────────────────────
# Recuentos, dump completo y dump editorial leen la MISMA instantánea (pg_export_snapshot
# en una sesión que se mantiene abierta hasta el paso 2): lo que la cola o la app escriban
# mientras tanto no descuadra el .json con el dump.
cd "$BACKUP_DIR"
foto_abrir
if [[ -f "$completa" && -f "$completa.sha256" && -f "datamaps-$fecha.json" ]] && sha256sum -c --quiet "$completa.sha256" 2>/dev/null; then
    log "1. $completa ya existe con sha válido: no se repite (ni sus recuentos)"
else
    log "1. pg_dump -Fc completo → $completa (+ recuentos de la instantánea $FOTO_ID)"
    # Los recuentos son la foto con la que se compara al restaurar: no se regeneran si el
    # dump se reutiliza. Con privilegios (sin --no-privileges): los GRANT de app_web (148)
    # viajan en el dump y restore.sh crea antes los roles que falten.
    recuentos_json "$DB_NAME" "$FOTO_ID" > "datamaps-$fecha.json.part"
    pg_dump_bd -d "$DB_NAME" --snapshot="$FOTO_ID" -Fc -Z 6 --no-owner "${EXTENSIONES[@]}" > "$completa.part"
    mv "$completa.part" "$completa"; mv "datamaps-$fecha.json.part" "datamaps-$fecha.json"
    sha256sum "$completa" > "$completa.sha256"
    log "   $(du -h "$completa" | cut -f1) en $(( $(date +%s) - inicio )) s; esquema v$(jq -r .schema_migrations "datamaps-$fecha.json")"
fi

# ── 2. Dump editorial (irreproducible) + roles ──────────────────────────────────
log "2. pg_dump editorial → $editorial y globals"
# Sin privilegios a propósito: restore-editorial.sh copia filas sobre una BD que ya tiene
# los GRANT de sus migraciones (y descarta las ACL del dump).
pg_dump_bd -d "$DB_NAME" --snapshot="$FOTO_ID" -Fc -Z 6 --no-owner --no-privileges "${EDITORIAL[@]}" > "$editorial.part"
foto_cerrar
mv "$editorial.part" "$editorial"
sha256sum "$editorial" > "$editorial.sha256"
docker exec "$DB_CONTAINER" pg_dumpall -U "$DB_USER" --globals-only > "globals-$fecha.sql"
log "   editorial $(du -h "$editorial" | cut -f1)"

# ── 3. Subida cifrada y comprobación ────────────────────────────────────────────
if [[ $local_solo -eq 0 ]]; then
    log "3. rclone copy → $REMOTE/diarias y $REMOTE/editoriales"
    $RCLONE copy --filter "- *editorial*" --filter "+ datamaps-$fecha.*" --filter "+ globals-$fecha.sql" --filter "- *" . "$REMOTE/diarias"
    $RCLONE copy --filter "+ $editorial" --filter "+ $editorial.sha256" --filter "- *" . "$REMOTE/editoriales"
    # cryptcheck compara el hash real a través del cifrado. Solo si el remoto NO es crypt
    # (pruebas con un directorio o un remoto en claro) se usa check, que ahí sí compara hashes.
    if es_crypt; then
        $RCLONE cryptcheck --one-way --include "datamaps-$fecha.dump" . "$REMOTE/diarias"
    else
        $RCLONE check --one-way --include "datamaps-$fecha.dump" . "$REMOTE/diarias"
    fi
    if [[ $(date +%u) -eq 7 ]]; then
        log "   domingo: copia semanal"
        $RCLONE copy --filter "- *editorial*" --filter "+ datamaps-$fecha.*" --filter "- *" . "$REMOTE/semanales"
    fi

    # ── 4. Rotación remota ──────────────────────────────────────────────────────
    log "4. rotación: $RETENER_DIARIAS diarias, $RETENER_SEMANALES semanales, $RETENER_EDITORIALES editoriales"
    rotar "$REMOTE/diarias" datamaps- "$RETENER_DIARIAS"
    rotar "$REMOTE/semanales" datamaps- "$RETENER_SEMANALES"
    rotar "$REMOTE/editoriales" datamaps-editorial- "$RETENER_EDITORIALES"
    # globals antiguos: los de más de RETENER_DIARIAS días en diarias/
    for g in $($RCLONE lsf "$REMOTE/diarias" --include 'globals-*.sql' | sort | head -n -"$RETENER_DIARIAS"); do
        $RCLONE deletefile "$REMOTE/diarias/$g"
    done

    # ── 5. Raw lake ─────────────────────────────────────────────────────────────
    if [[ $raw_lake -eq 1 && -n "$RAW_LAKE_DIR" ]]; then
        if [[ -d "$RAW_LAKE_DIR" ]]; then
            log "5. rclone sync del raw lake ($RAW_LAKE_DIR)"
            $RCLONE sync "$RAW_LAKE_DIR" "$REMOTE/raw-lake" --backup-dir "$REMOTE/raw-lake-borrados/$fecha" --fast-list
            # Sin hash común a través del crypt: aquí solo se comprueba que todo está y con su tamaño.
            $RCLONE check --one-way --size-only "$RAW_LAKE_DIR" "$REMOTE/raw-lake" --fast-list -q
            rotar_dias "$REMOTE/raw-lake-borrados" "$RETENER_RAW_BORRADOS_DIAS"
        else
            log "5. aviso: RAW_LAKE_DIR=$RAW_LAKE_DIR no existe; el raw lake no se copia"
        fi
    fi
fi

# ── 6. Local: solo la última completa y la última editorial ─────────────────────
log "6. limpieza local (queda la última de cada)"
ls -1 datamaps-20*.dump 2>/dev/null | grep -v editorial | sort | head -n -1 | while read -r f; do g=${f#datamaps-}; rm -f "$f" "$f.sha256" "${f%.dump}.json" "globals-${g%.dump}.sql"; done || true
ls -1 datamaps-editorial-*.dump 2>/dev/null | sort | head -n -1 | while read -r f; do rm -f "$f" "$f.sha256"; done || true
ls -1 globals-*.sql 2>/dev/null | sort | head -n -1 | xargs -r rm -f

log "✓ copia $fecha completa en $(( $(date +%s) - inicio )) s"
hc ok
