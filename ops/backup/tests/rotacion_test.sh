#!/usr/bin/env bash
# Prueba la rotación de lib.sh con rclone sobre un directorio local (sin B2 ni crypt):
# 12 días de copias → quedan 7 diarias, 4 semanales, 30 editoriales (todas), y cada
# borrado se lleva su .sha256 y su .json; y raw-lake-borrados/<fecha> conserva 30 días.
# Uso: bash ops/backup/tests/rotacion_test.sh
set -Eeuo pipefail
command -v rclone >/dev/null || { echo "hace falta rclone"; exit 1; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
export BACKUP_DIR=$tmp/local DATAMAPS_BACKUP_ENV=/dev/null REMOTE=$tmp/remoto HC_URL=
export RCLONE_CONFIG=$tmp/rclone.conf; touch "$RCLONE_CONFIG"   # sin remotos: rutas locales
source "$(dirname "$0")/../lib.sh"
cargar_config

mkdir -p "$REMOTE/diarias" "$REMOTE/semanales" "$REMOTE/editoriales"
for d in $(seq 1 12); do
    f=$(printf 'datamaps-2026-10-%02d' "$d")
    touch "$REMOTE/diarias/$f.dump" "$REMOTE/diarias/$f.dump.sha256" "$REMOTE/diarias/$f.json"
    touch "$REMOTE/editoriales/datamaps-editorial-2026-10-$(printf %02d "$d").dump"
    (( d % 7 == 4 )) && touch "$REMOTE/semanales/$f.dump"   # «domingos»
done
for d in 1 2 3 4 5; do touch "$REMOTE/semanales/datamaps-2026-09-0$d.dump"; done   # 7 semanales en total

rotar "$REMOTE/diarias" datamaps- 7
rotar "$REMOTE/semanales" datamaps- 4
rotar "$REMOTE/editoriales" datamaps-editorial- 30

n_d=$(ls "$REMOTE/diarias"/*.dump | wc -l); n_s=$(ls "$REMOTE/semanales"/*.dump | wc -l); n_e=$(ls "$REMOTE/editoriales"/*.dump | wc -l)
[[ $n_d -eq 7 ]] || { echo "✗ diarias: $n_d ≠ 7"; exit 1; }
[[ $n_s -eq 4 ]] || { echo "✗ semanales: $n_s ≠ 4"; exit 1; }
[[ $n_e -eq 12 ]] || { echo "✗ editoriales: $n_e ≠ 12"; exit 1; }
[[ -f "$REMOTE/diarias/datamaps-2026-10-12.dump" && ! -f "$REMOTE/diarias/datamaps-2026-10-05.dump" ]] || { echo "✗ se ha borrado la reciente o conservado la vieja"; exit 1; }
[[ ! -f "$REMOTE/diarias/datamaps-2026-10-01.json" && ! -f "$REMOTE/diarias/datamaps-2026-10-01.dump.sha256" ]] || { echo "✗ quedan compañeros .json/.sha256 huérfanos"; exit 1; }
# 7 semanales (09-01…09-05, 10-04, 10-11) → quedan las 4 más recientes: 09-04, 09-05, 10-04, 10-11.
[[ -f "$REMOTE/semanales/datamaps-2026-10-11.dump" && -f "$REMOTE/semanales/datamaps-2026-09-04.dump" && ! -f "$REMOTE/semanales/datamaps-2026-09-03.dump" ]] || { echo "✗ semanales mal rotadas"; exit 1; }

# raw-lake-borrados/<fecha>: con hoy = 2026-10-26 y 30 días, se purgan los anteriores al
# 2026-09-26; lo que no tiene nombre de fecha no se toca.
for d in 2026-08-01 2026-09-25 2026-09-26 2026-10-20 otra; do
    mkdir -p "$REMOTE/raw-lake-borrados/$d/ine"; touch "$REMOTE/raw-lake-borrados/$d/ine/x.json"
done
rotar_dias "$REMOTE/raw-lake-borrados" 30 2026-10-26
quedan=$(cd "$REMOTE/raw-lake-borrados" && ls | sort | tr '\n' ' ')
[[ "$quedan" == "2026-09-26 2026-10-20 otra " ]] || { echo "✗ raw-lake-borrados: quedan «$quedan»"; exit 1; }

# es_crypt: un directorio o un remoto en claro no lo son (backup.sh usa check); un crypt sí (cryptcheck).
es_crypt && { echo "✗ es_crypt: un directorio local no es crypt"; exit 1; }
printf '[c]\ntype = crypt\nremote = %s\npassword = %s\n[l]\ntype = local\n' "$tmp/cifrado" "$($RCLONE obscure prueba)" > "$RCLONE_CONFIG"
REMOTE=c: es_crypt || { echo "✗ es_crypt: c: es crypt"; exit 1; }
REMOTE=l:algo es_crypt && { echo "✗ es_crypt: l: no es crypt"; exit 1; }
echo "✓ rotación: 7 diarias, 4 semanales, 12 editoriales, sin huérfanos; raw-lake-borrados a 30 días"
