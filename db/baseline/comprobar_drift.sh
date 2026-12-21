#!/usr/bin/env bash
# Lista las tablas que están en db/baseline/esquema.sql y que NO crea ninguna migración
# (drift de la BD de desarrollo), y al revés. Es un AVISO: sale 0 salvo con --estricto.
# Cada tabla que salga aquí se decide: o va a excluir.txt, o se escribe una migración de
# reconciliación como la 109.
set -euo pipefail
cd "$(dirname "$0")/../.."
estricto=0; [[ "${1:-}" == "--estricto" ]] && estricto=1
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

# Tablas del esquema volcado (CREATE TABLE esquema.tabla, sin particiones «PARTITION OF»
# porque esas las crean las funciones add_*_partition al ingerir).
grep -oE '^CREATE TABLE [a-z_]+\.[a-z_0-9]+' db/baseline/esquema.sql \
  | awk '{print $3}' | sort -u > "$tmp/baseline.txt"

# Tablas que crean las migraciones, con o sin esquema (sin esquema = public).
grep -hoiE 'CREATE TABLE( IF NOT EXISTS)? +([a-z_]+\.)?[a-z_0-9]+' db/migrations/*.up.sql \
  | sed -E 's/CREATE TABLE( IF NOT EXISTS)? +//I' | tr 'A-Z' 'a-z' \
  | sed -E '/\./!s/^/public./' | sort -u > "$tmp/migraciones.txt"
# Las migraciones también crean tablas con CREATE TABLE … PARTITION OF (fijas) y las
# funciones add_*_partition crean el resto en tiempo de ejecución: no cuentan como drift.

solo_bd=$(comm -23 "$tmp/baseline.txt" "$tmp/migraciones.txt" | grep -vE '_default$|audit_log_[0-9]|generales_[0-9]' || true)
solo_mig=$(comm -13 "$tmp/baseline.txt" "$tmp/migraciones.txt" || true)

rc=0
if [[ -n "$solo_bd" ]]; then
    echo "⚠ Tablas en el baseline que ninguna migración crea (drift de la BD de dev):"
    echo "$solo_bd" | sed 's/^/    /'
    rc=1
fi
if [[ -n "$solo_mig" ]]; then
    echo "ℹ Tablas que crean las migraciones y no están en el baseline (borradas después, o en excluir.txt):"
    echo "$solo_mig" | sed 's/^/    /'
fi
[[ $rc -eq 0 ]] && echo "✓ Sin drift de tablas entre el baseline y las migraciones."
[[ $estricto -eq 1 ]] && exit $rc
exit 0
