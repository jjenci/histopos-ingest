#!/usr/bin/env bash
# Instala (o actualiza) las unidades systemd --user de copia y drill en el servidor, con el
# usuario que ejecuta Docker (rootless). No ejecuta ninguna copia. Antes hace falta:
#   1. rclone en ~/.local/bin (https://rclone.org/install/#linux-precompiled) y
#      ~/.config/rclone/rclone.conf con el remoto de almacenamiento y, encima, copias (crypt).
#   2. ~/.config/datamaps-backup.env (0600) a partir de datamaps-backup.env.example.
#   3. linger: `loginctl enable-linger $USER` (si no, los timers mueren al cerrar sesión).
# Uso: ops/backup/instalar-vps.sh [--sin-drill]
set -Eeuo pipefail
cd "$(dirname "$0")"
sin_drill=0; [[ "${1:-}" == "--sin-drill" ]] && sin_drill=1

fallo=0
comprobar() { if eval "$2"; then echo "  ✓ $1"; else echo "  ✗ $1"; fallo=1; fi; }
echo "→ Prerrequisitos"
comprobar "rclone en el PATH" "command -v rclone >/dev/null"
comprobar "remoto rclone 'copias:' definido" "rclone listremotes 2>/dev/null | grep -qx 'copias:'"
comprobar "~/.config/datamaps-backup.env existe (0600)" "test -f ~/.config/datamaps-backup.env && test \"\$(stat -c %a ~/.config/datamaps-backup.env)\" = 600"
comprobar "linger activo para $USER" "loginctl show-user \"$USER\" -p Linger 2>/dev/null | grep -q yes"
comprobar "docker (rootless) responde" "docker ps >/dev/null 2>&1"
comprobar "contenedor datamaps-db en marcha" "docker ps --format '{{.Names}}' | grep -qx datamaps-db"
comprobar "este checkout está en ~/datamaps-ingest (ruta de ExecStart)" "test \"\$(cd ../.. && pwd)\" = \"$HOME/datamaps-ingest\""
[[ $fallo -eq 0 ]] || { echo "Arregla lo marcado con ✗ y vuelve a lanzar."; exit 1; }

echo "→ Unidades"
mkdir -p ~/.config/systemd/user
cp systemd/datamaps-backup.service systemd/datamaps-backup.timer systemd/datamaps-backup-fallo.service ~/.config/systemd/user/
[[ $sin_drill -eq 0 ]] && cp systemd/datamaps-drill.service systemd/datamaps-drill.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now datamaps-backup.timer
[[ $sin_drill -eq 0 ]] && systemctl --user enable --now datamaps-drill.timer
systemctl --user list-timers 'datamaps-*' --no-pager
echo
echo "Listo. Primera copia a mano (y mira que llegue al remoto):"
echo "  systemctl --user start datamaps-backup.service && journalctl --user -u datamaps-backup -f"
