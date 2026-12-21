"""RETIRADO: las lindes de OpenHistoricalMap se cargan con `datamaps-ingest hist-ohm-sync`.

Este script hacia una carga inicial que no se podia repetir y un `--reprocesar` que no
creaba entidades nuevas, y leia dos volcados de Overpass (`paises_body.json`,
`ways_geom.json`) que no se podian volver a generar porque la consulta no estaba en el
repositorio. Todo eso vive ahora en `datamaps_ingest.hist_ohm` (sincronizacion
idempotente) y `datamaps_ingest.sources.ohm_fronteras` (descarga reproducible). Ver
docs/ingesta-ohm.md.

Se queda como envoltorio de una sola cosa que se sigue usando suelta:
  --solo-cobertura   refresca hist.shape_tierra y hist.cobertura_anual y sale.
"""
from __future__ import annotations

import argparse
import os
import sys

import psycopg

from datamaps_ingest.hist_ohm import refresca_cobertura


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solo-cobertura", action="store_true",
                    help="solo refresca hist.cobertura_anual y sale")
    args, resto = ap.parse_known_args(argv)
    if not args.solo_cobertura:
        print("load_ohm_countries.py esta retirado: usa `datamaps-ingest hist-ohm-sync "
              "[--archivo F] [--dry-run] [--sin-cobertura]` (docs/ingesta-ohm.md).", file=sys.stderr)
        return 2
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=False) as conn:
        refresca_cobertura(conn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
