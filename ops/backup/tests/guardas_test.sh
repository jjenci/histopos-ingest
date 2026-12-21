#!/usr/bin/env bash
# Prueba, SIN base de datos, las guardas de restore.sh y restore-editorial.sh y que
# drill.sh anota FALLO:
# `docker` y `rclone` son stubs en el PATH que apuntan cada llamada en un log. Una guarda
# que no frena se ve porque el script llega a llamar a algo más que `docker ps`.
#   restore.sh: destino = $DB_NAME exige --forzar-produccion y web/worker parados, en los
#   dos modos (fichero y --desde-remoto) y con las opciones en cualquier orden; si
#   `docker ps` falla, se niega (falla cerrado); --simular no toca nada.
#   restore-editorial.sh: las mismas sobre producción, y además no acepta un destino que
#   sea una auxiliar (…_editorial_tmp) ni uno cuya auxiliar pase de 63 caracteres.
#   drill.sh: un fallo de un comando (trampa ERR) y uno de morir dejan FALLO en drills.log.
# Uso: bash ops/backup/tests/guardas_test.sh
set -Eeuo pipefail
dir=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
cat > "$tmp/bin/docker" <<'FIN'
#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
if [[ "$1" == ps ]]; then
    [[ -n "${STUB_PS_FALLA:-}" ]] && exit 1
    printf '%s\n' ${STUB_EN_MARCHA:-}
    exit 0
fi
if [[ "$*" == *pg_database_size* && -n "${STUB_BD_BYTES:-}" ]]; then echo "$STUB_BD_BYTES"; exit 0; fi
exit 1
FIN
printf '#!/usr/bin/env bash\necho "rclone $*" >> "$STUB_LOG"\nexit 1\n' > "$tmp/bin/rclone"
chmod +x "$tmp/bin/docker" "$tmp/bin/rclone"
touch "$tmp/copia.dump"

fallos=0
# caso <descripción> <rc esperado: 0|no0> <texto esperado en la salida> <VAR=… para el entorno> -- <script> <args…>
caso() {
    local desc=$1 rc_esp=$2 texto=$3; shift 3
    local vars=(); while [[ "$1" != -- ]]; do vars+=("$1"); shift; done; shift
    local script=$1; shift
    : > "$tmp/log"; rm -f "$tmp/b/drills.log"
    local rc=0 salida
    salida=$(env -i PATH="$tmp/bin:$PATH" HOME="$tmp" STUB_LOG="$tmp/log" BACKUP_DIR="$tmp/b" \
                 DATAMAPS_BACKUP_ENV=/dev/null REMOTE=copias: HC_URL= "${vars[@]}" \
                 bash "$dir/$script" "$@" 2>&1) || rc=$?
    local ok=1
    if [[ $rc_esp == 0 ]]; then [[ $rc -eq 0 ]] || ok=0; else [[ $rc -ne 0 ]] || ok=0; fi
    [[ "$salida" == *"$texto"* ]] || ok=0
    # Ninguna guarda puede dejar pasar a nada que no sea `docker ps` (salvo en los casos de drill).
    if [[ "$script" == restore*.sh ]] && grep -vq '^docker ps' "$tmp/log"; then ok=0; fi
    if [[ $ok -eq 1 ]]; then
        echo "  ✓ $desc"
    else
        echo "  ✗ $desc (rc=$rc)"; echo "$salida" | sed 's/^/      | /'; sed 's/^/      llamada: /' "$tmp/log"; fallos=1
    fi
}

echo "→ restore.sh"
caso "--desde-remoto … datamaps --forzar-produccion con el worker en marcha: no restaura" no0 "datamaps-worker sigue en marcha" \
     STUB_EN_MARCHA=datamaps-worker -- restore.sh --desde-remoto 2026-10-25 datamaps --forzar-produccion
caso "--forzar-produccion delante de --desde-remoto: misma guarda" no0 "datamaps-web-prod sigue en marcha" \
     STUB_EN_MARCHA="otra datamaps-web-prod" -- restore.sh --forzar-produccion --desde-remoto ultimo datamaps
caso "--desde-remoto … datamaps sin --forzar-produccion: no restaura" no0 "sin --forzar-produccion" \
     -- restore.sh --desde-remoto 2026-10-25 datamaps
caso "fichero → datamaps sin --forzar-produccion: no restaura" no0 "sin --forzar-produccion" \
     -- restore.sh "$tmp/copia.dump" datamaps
caso "fichero → datamaps --forzar-produccion con la web en marcha: no restaura" no0 "datamaps-web sigue en marcha" \
     STUB_EN_MARCHA=datamaps-web -- restore.sh "$tmp/copia.dump" datamaps --forzar-produccion
caso "docker ps falla: se niega (falla cerrado)" no0 "docker ps falla" \
     STUB_PS_FALLA=1 -- restore.sh --desde-remoto ultimo datamaps --forzar-produccion
caso "DB_NAME de la configuración manda: también protege otro nombre" no0 "sin --forzar-produccion" \
     DB_NAME=produccion -- restore.sh --desde-remoto ultimo produccion
caso "--simular sobre producción con todo parado: imprime el plan (al lado e intercambio) y no toca nada" 0 "datamaps → datamaps_anterior" \
     STUB_EN_MARCHA=datamaps-db -- restore.sh --desde-remoto ultimo datamaps --forzar-produccion --simular
caso "--simular sobre otra BD: no mira contenedores ni toca nada" 0 "no se ha tocado nada" \
     -- restore.sh --desde-remoto ultimo datamaps_drill --simular
caso "argumentos de más: uso" no0 "restore.sh <fichero.dump" \
     -- restore.sh "$tmp/copia.dump" datamaps_x sobra
caso "destino tan largo que <destino>_anterior no cabe en 63: no restaura" no0 "demasiado largo" \
     -- restore.sh "$tmp/copia.dump" "datamaps_$(printf 'x%.0s' {1..50})"

echo "→ restore-editorial.sh"
caso "editorial → datamaps sin --forzar-produccion: no toca nada" no0 "sin --forzar-produccion" \
     -- restore-editorial.sh "$tmp/copia.dump" datamaps
caso "editorial → datamaps --forzar-produccion con el worker en marcha: no toca nada" no0 "datamaps-worker sigue en marcha" \
     STUB_EN_MARCHA="datamaps-db datamaps-worker" -- restore-editorial.sh --forzar-produccion "$tmp/copia.dump" datamaps
caso "editorial con docker ps roto: se niega (falla cerrado)" no0 "docker ps falla" \
     STUB_PS_FALLA=1 -- restore-editorial.sh "$tmp/copia.dump" datamaps --forzar-produccion
caso "destino que es una auxiliar: no" no0 "parece la auxiliar" \
     -- restore-editorial.sh "$tmp/copia.dump" datamaps_editorial_tmp
caso "auxiliar de más de 63 caracteres: no" no0 "demasiado largo" \
     -- restore-editorial.sh "$tmp/copia.dump" "d_$(printf 'x%.0s' {1..50})"
caso "--simular sobre producción con todo parado: plan en una transacción, sin CASCADE" 0 "TRUNCATE sin CASCADE" \
     STUB_EN_MARCHA=datamaps-db -- restore-editorial.sh "$tmp/copia.dump" datamaps --forzar-produccion --simular
caso "--simular sobre otra BD: no mira contenedores ni toca nada" 0 "no se ha tocado nada" \
     -- restore-editorial.sh --simular "$tmp/copia.dump" datamaps_reconstruida
caso "editorial sin destino: uso" no0 "restore-editorial.sh <datamaps-editorial" \
     -- restore-editorial.sh "$tmp/copia.dump"

echo "→ drill.sh"
caso "un comando que falla (trampa ERR) deja FALLO en drills.log" no0 "" \
     -- drill.sh 2026-10-25
grep -q $'\tFALLO\t' "$tmp/b/drills.log" 2>/dev/null && echo "  ✓ … FALLO anotado" || { echo "  ✗ drills.log sin FALLO tras el error"; fallos=1; }
caso "morir (disco insuficiente) deja FALLO en drills.log" no0 "hacen falta" \
     STUB_BD_BYTES=999999999999999999 -- drill.sh 2026-10-25
grep -q $'\tFALLO\t' "$tmp/b/drills.log" 2>/dev/null && echo "  ✓ … FALLO anotado" || { echo "  ✗ drills.log sin FALLO tras morir"; fallos=1; }

[[ $fallos -eq 0 ]] || { echo "✗ guardas_test"; exit 1; }
echo "✓ guardas de restore.sh y restore-editorial.sh y FALLO de drill.sh"
