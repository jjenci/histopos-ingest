#!/usr/bin/env bash
# Prueba cargar_config (lib.sh): los comentarios al final de línea, los espacios y las
# comillas no se cuelan en los valores, el entorno manda sobre el fichero, y el
# datamaps-backup.env.example del repo no tiene comentarios en línea (systemd no los
# quita en EnvironmentFile=). Uso: bash ops/backup/tests/config_test.sh
set -Eeuo pipefail
dir=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fallos=0
igual() {  # igual <nombre> <obtenido> <esperado>
    if [[ "$2" == "$3" ]]; then echo "  ✓ $1"; else echo "  ✗ $1: «$2» ≠ «$3»"; fallos=1; fi
}
# Cada caso en un bash limpio: solo hereda las variables que se le pasan.
leer() {  # leer <fichero env> <variable> [VAR=valor del entorno…]
    local f=$1 v=$2; shift 2
    env -i PATH="$PATH" HOME="$tmp" BACKUP_DIR="$tmp/b" DATAMAPS_BACKUP_ENV="$f" "$@" \
        bash -c 'source "$1/lib.sh"; cargar_config; printf "%s" "${!2}"' _ "$dir" "$v"
}

echo "→ el ejemplo del repo"
ej=$dir/datamaps-backup.env.example
igual DB_CONTAINER "$(leer "$ej" DB_CONTAINER)" datamaps-db
igual REMOTE "$(leer "$ej" REMOTE)" copias:
igual HC_URL "$(leer "$ej" HC_URL)" ""
igual RESTORE_JOBS "$(leer "$ej" RESTORE_JOBS)" 2
if grep -nE '^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*=.*[[:space:]]#' "$ej"; then
    echo "  ✗ el ejemplo tiene comentarios al final de una línea KEY=valor (systemd los tomaría como valor)"; fallos=1
else
    echo "  ✓ el ejemplo no tiene comentarios en línea"
fi

echo "→ formatos tolerados"
cat > "$tmp/env" <<'FIN'
# comentario
DB_CONTAINER=otra-db          # contenedor
  REMOTE = b2:copias/   # espacios alrededor y barra final
HC_URL=                           # vacío con comentario
RESTORE_JOBS=4	# tabulador
RAW_LAKE_DIR="/ruta con # almohadilla"   # entre comillas
RETENER_DIARIAS=9
HC_DRILL_URL=https://hc-ping.com/abc#fragmento
NO ES UNA CLAVE=valor
FIN
igual "comentario tras el valor" "$(leer "$tmp/env" DB_CONTAINER)" otra-db
igual "espacios y barra final" "$(leer "$tmp/env" REMOTE)" b2:copias
igual "vacío con comentario" "$(leer "$tmp/env" HC_URL)" ""
igual "tabulador antes del comentario" "$(leer "$tmp/env" RESTORE_JOBS)" 4
igual "comillas con # dentro" "$(leer "$tmp/env" RAW_LAKE_DIR)" "/ruta con # almohadilla"
igual "# sin espacio delante es parte del valor" "$(leer "$tmp/env" HC_DRILL_URL)" "https://hc-ping.com/abc#fragmento"
igual "el entorno manda" "$(leer "$tmp/env" RETENER_DIARIAS RETENER_DIARIAS=3)" 3
igual "por defecto si no está" "$(leer "$tmp/env" DB_NAME)" datamaps

[[ $fallos -eq 0 ]] || { echo "✗ config_test"; exit 1; }
echo "✓ config: sin comentarios ni espacios en los valores"
