"""Genera `catalogs/chronoatlas_ficheros.csv` desde el tar de un commit de ChronoAtlas.

La lista de lo que se fija está en `sources/chronoatlas.clasifica_ruta`: todo `data/events`,
`data/sources` y `data/polities`, los cruces con su licencia y las relaciones de OHM. Nada se extrae
ni se ejecuta: el tar es un dato no confiable.

    python scripts/chronoatlas_catalogo.py F.tar [--sumas SHA256SUMS] [--salida catalogs/x.csv]

Sin `--salida`, a la salida estándar. `--sumas` cruza cada sha256 con una lista `sha256  ruta` hecha
aparte (`sha256sum`, sobre otra copia). Una versión nueva: también hay que actualizar el commit y
el sha256 de `data/LICENSE` en `catalogs/hist_fuentes_versiones.csv`, y revisar a mano las licencias
de cada carpeta, `TIPOS_EVENTO` y `TIPOS_UNIDAD`.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from datamaps_ingest.sources.chronoatlas import catalogo_csv, catalogo_de_tar


def _lee_sumas(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for linea in path.read_text(encoding="utf-8").splitlines():
        sha, _, ruta = linea.partition("  ")
        out[ruta] = sha
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tar", type=Path)
    ap.add_argument("--sumas", type=Path)
    ap.add_argument("--salida", type=Path)
    args = ap.parse_args()
    filas = catalogo_de_tar(args.tar)
    if args.sumas is not None:
        sumas = _lee_sumas(args.sumas)
        malas = [f.ruta for f in filas if sumas.get(f.ruta) != f.sha256]
        if malas:
            print(f"no cuadran con {args.sumas}: {malas[:5]}", file=sys.stderr)
            return 1
    texto = catalogo_csv(filas)
    if args.salida is None:
        sys.stdout.write(texto)
    else:
        args.salida.write_text(texto, encoding="utf-8", newline="")
    print(len(filas), dict(Counter(f.uso for f in filas)), dict(Counter(f.licencia for f in filas)),
          sum(f.bytes for f in filas), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
