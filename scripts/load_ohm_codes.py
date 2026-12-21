"""Puebla `hist.entity_code` con los codigos ISO 3166 que Wikidata da a cada QID.

Desde la 134 es un paso de `datamaps-ingest hist-ohm-sync` (`hist_ohm._wikidata`): este
script lo ejecuta suelto, sin descargar OHM, para refrescar solo los codigos.

DOS FUENTES, DOS AFIRMACIONES. El QID y la referencia a la relacion de OHM las afirma OHM;
los codigos ISO (P298 alpha-3, P297 alpha-2, P773 ISO 3166-3: `CSHH`, `SUHH`, `YUCS`), los
afirma Wikidata. La afirmacion de Wikidata se REUTILIZA por locator (antes se creaba una
nueva en cada ejecucion), y un lote que falla tras los reintentos ya no se salta en
silencio: el script sale con codigo 1 y dice cual.

Uso:  docker run --rm --network datamaps_net -e DATABASE_URL -v <repo>/ingest:/app \
          -v <repo>/scripts:/scripts -w /app --entrypoint python datamaps-ingest:latest \
          /scripts/load_ohm_codes.py [--dry-run]
"""
from __future__ import annotations

import argparse
import os
import sys

import psycopg

from datamaps_ingest.hist_ohm import Informe, _wikidata


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="consulta y cuenta, no confirma")
    args = ap.parse_args(argv)
    inf = Informe()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=False) as conn:
        with conn.cursor() as cur:
            _wikidata(cur, inf, print)
        if args.dry_run:
            conn.rollback()
        else:
            conn.commit()
    print("OK  " + ", ".join(f"{k}={v}" for k, v in sorted(inf.c.items())))
    for e in inf.errores:
        print(f"ERROR {e}", file=sys.stderr)
    return 1 if inf.errores else 0


if __name__ == "__main__":
    sys.exit(main())
