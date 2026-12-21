#!/usr/bin/env bash
# Simulacro mensual de restauración en el servidor: baja la última copia del remoto, la
# restaura en datamaps_drill, comprueba versión y recuentos, hace una consulta de humo,
# borra la BD y anota una línea en drills.log (el registro de simulacros).
#
# Lo lanza datamaps-drill.timer (primer domingo de mes, 04:30). A mano: ops/backup/drill.sh [FECHA]
# Comparte el cerrojo de backup.sh (espera hasta 3 h a que acabe la copia de las 03:30).
# Disco: exige libre en BACKUP_DIR el tamaño de la BD de producción (la restaurada ocupa
# lo mismo) más el del último dump (la descarga), como dice docs/operacion-bd.md § 4.
# Cualquier fallo (también los de morir) deja una línea FALLO en drills.log.
set -Eeuo pipefail
source "$(dirname "$0")/lib.sh"
cargar_config
fecha=${1:-ultimo}
bd=datamaps_drill
HC_URL=${HC_DRILL_URL:-$HC_URL}
inicio=$(date +%s)

anotar() { printf '%s\t%s\t%s\t%s\t%s\n' "$(date +%F)" "$fecha" "$(( $(date +%s) - inicio ))s" "$1" "$(hostname)" >> "$BACKUP_DIR/drills.log"; }
fallo() { hc fail "drill.sh falló en la línea $1: $(tail -n 20 "$BACKUP_DIR/backup.log")"; }
terminar() { local rc=$?; [[ $rc -eq 0 ]] || anotar FALLO; }
trap 'fallo $LINENO' ERR
trap terminar EXIT

hc start
cerrojo 10800 drill
gb() { echo $(( $1 / 1024 / 1024 / 1024 )); }
bd_bytes=$(q_bd "SELECT pg_database_size(current_database())")
ultimo=$(ls -S "$BACKUP_DIR"/datamaps-20*.dump 2>/dev/null | grep -v editorial | head -1 || true)
if [[ -n "$ultimo" ]]; then dump_bytes=$(stat -c %s "$ultimo"); else dump_bytes=$(( 5 * 1024 * 1024 * 1024 )); fi
necesario=$(( bd_bytes + dump_bytes ))
libre=$(df --output=avail -B1 "$BACKUP_DIR" | tail -1)
(( libre > necesario )) || morir "drill: quedan $(gb "$libre") GB libres y hacen falta $(gb "$necesario") (BD $(gb "$bd_bytes") + dump $(gb "$dump_bytes"))"

log "── drill de restauración ($fecha → $bd)"
q_bd "DROP DATABASE IF EXISTS $bd WITH (FORCE)" postgres
"$(dirname "$0")/restore.sh" --desde-remoto "$fecha" "$bd"

# Humo: lo que un usuario tocaría primero.
escenarios=$(q_bd "SELECT count(*) FROM analysis.escenario" "$bd")
muni=$(q_bd "SELECT count(*) FROM geo.municipio WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(-3.7, 40.4), 4326))" "$bd")
obs=$(q_bd "SELECT count(*) FROM indicadores.observacion" "$bd")
log "   humo: $escenarios escenarios, $obs observaciones, municipio en Madrid=$muni"
[[ "$muni" -ge 1 ]] || morir "la consulta espacial no encuentra municipio en Madrid"

q_bd "DROP DATABASE $bd WITH (FORCE)" postgres
rm -f "$BACKUP_DIR"/restaurar/datamaps-*.dump
anotar OK
log "✓ drill correcto en $(( $(date +%s) - inicio )) s; anotado en $BACKUP_DIR/drills.log"
hc ok
