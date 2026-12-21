#!/usr/bin/env python3
"""
Descarga ZIPs de resultados de infoelectoral.interior.gob.es (Ministerio del Interior).

IMPORTANTE: ejecútalo en una máquina LOCAL. El host del Ministerio no responde
desde algunos centros de datos (bloqueo TCP).

Cada proceso electoral es un ZIP con nombre `TTYYYYMM_AMBITO.zip`:
  TT      tipo de proceso (ver TIPO_NOMBRES; lo fija FICHEROS.rtf del propio ZIP)
  YYYYMM  año y mes de la elección
  AMBITO  MESA (detalle por mesa) | MUNI (por municipio) | TOTA (totales)

La URL directa es `https://infoelectoral.interior.gob.es/estaticos/docxl/apliextr/<clave>.zip`.
El patrón sale de las listas de descarga que publica el mirror
JaimeObregon/infoelectoral (`assets/senado.txt`, `europeas.txt`, `municipales.txt`),
que las compiló del portal oficial.

Uso:
    pip install requests
    # Lo normal: claves concretas, sin pasar por la página de descargas.
    python download_infoelectoral.py --claves 03202307_MUNI 07202406_MUNI 04202305_MUNI
    python download_infoelectoral.py --dest ~/descargas/infoelectoral --claves 03202307_MUNI

    # Modo listado (heredado): rastrea la página de descargas en busca de enlaces
    # .zip y filtra por tipo. La página se pinta con JavaScript, así que lo normal es
    # que no encuentre nada: en ese caso el script lo dice y sugiere --claves.
    pip install beautifulsoup4
    python download_infoelectoral.py --tipos 03 07

Después, el ZIP se carga con
    docker compose run --rm -v <dir>:/zips:ro ingest \
        python -m datamaps_ingest.cli ingest-mir --tipo senado --anio 2023 --mes 7 \
        --zip /zips/03202307_MUNI.zip
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

BASE_URL = "https://infoelectoral.interior.gob.es"
DOWNLOAD_PAGE = f"{BASE_URL}/es/elecciones-celebradas/area-de-descargas/"
URL_ZIP = f"{BASE_URL}/estaticos/docxl/apliextr/{{clave}}.zip"

# User-Agent honesto: quién descarga y para qué. No se hace pasar por un navegador.
HEADERS = {
    "User-Agent": (
        "datamaps-ingest/0.1 download_infoelectoral "
        "(+https://github.com/jjenci/histopos-ingest; descarga puntual de datos "
        "publicos con atribucion)"
    )
}

# Códigos TT según FICHEROS.rtf (el documento de diseño que el Ministerio mete en
# cada ZIP). Antes este diccionario tenía 04 = europeas, 05 = municipales y
# 07 = autonómicas, y `--tipos` bajaba lo que no era.
TIPO_NOMBRES = {
    "01": "referendum",
    "02": "congreso",
    "03": "senado",
    "04": "municipales",
    "05": "autonomicas",
    "06": "cabildos",
    "07": "europeas",
    "10": "partidos-judiciales-y-diputaciones",
    "15": "juntas-generales",
}

PATRON_CLAVE = re.compile(r"^(\d{2})(\d{4})(\d{2})_(MESA|MUNI|TOTA)$")


def validar_clave(clave: str) -> str:
    """'03202307_MUNI' → la misma clave; cualquier otra forma → error de argparse."""
    m = PATRON_CLAVE.match(clave)
    if not m or m.group(1) not in TIPO_NOMBRES:
        raise argparse.ArgumentTypeError(
            f"{clave!r} no es una clave TTYYYYMM_(MESA|MUNI|TOTA) con un TT conocido "
            f"({', '.join(sorted(TIPO_NOMBRES))})"
        )
    return clave


def url_de_clave(clave: str) -> str:
    return URL_ZIP.format(clave=clave)


def get_zip_links(session: requests.Session) -> list[tuple[str, str]]:
    """(url, nombre) de cada ZIP enlazado en la página de descargas (modo listado)."""
    from bs4 import BeautifulSoup

    resp = session.get(DOWNLOAD_PAGE, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    links: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href: str = a["href"]
        if href.lower().endswith(".zip"):
            url = href if href.startswith("http") else urljoin(BASE_URL, href)
            filename = urlparse(url).path.split("/")[-1]
            if filename:
                links.append((url, filename))
    return links


def download_zip(
    session: requests.Session, url: str, dest: Path, filename: str
) -> bool:
    """Descarga un ZIP. Devuelve True si lo ha bajado ahora."""
    out_path = dest / filename
    if out_path.exists():
        print(f"  [skip] {filename} ya existe ({out_path.stat().st_size // 1024} KB)")
        return False

    print(f"  [↓] {url} ...", end=" ", flush=True)
    resp = session.get(url, headers=HEADERS, timeout=300, stream=True)
    resp.raise_for_status()

    tmp = out_path.with_suffix(".tmp")
    try:
        with tmp.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=65_536):
                f.write(chunk)
        if tmp.read_bytes()[:2] != b"PK":
            raise requests.RequestException(
                f"{url} no devolvió un ZIP (¿página de error?): no se guarda"
            )
        tmp.rename(out_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    size_mb = out_path.stat().st_size / 1_048_576
    print(f"OK ({size_mb:.1f} MB)")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dest", default="./infoelectoral_zips",
        help="Directorio destino (por defecto: ./infoelectoral_zips)",
    )
    parser.add_argument(
        "--claves", nargs="+", type=validar_clave, metavar="TTYYYYMM_AMBITO",
        help="ZIPs concretos por URL directa, p. ej. 03202307_MUNI 07202406_MUNI",
    )
    parser.add_argument(
        "--tipos", nargs="+", choices=sorted(TIPO_NOMBRES), metavar="TT",
        help="Modo listado: filtrar por tipo. "
             + " ".join(f"{k}={v}" for k, v in TIPO_NOMBRES.items()),
    )
    parser.add_argument(
        "--delay", type=float, default=1.5,
        help="Segundos entre descargas, por cortesía al servidor (por defecto: 1.5)",
    )
    args = parser.parse_args()
    if args.claves and args.tipos:
        parser.error("--claves y --tipos no se combinan")

    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    session = requests.Session()

    if args.claves:
        links = [(url_de_clave(c), f"{c}.zip") for c in args.claves]
    else:
        print(f"Obteniendo listado desde {DOWNLOAD_PAGE} …")
        try:
            links = get_zip_links(session)
        except requests.RequestException as e:
            print(f"\nERROR: no se pudo acceder al servidor: {e}", file=sys.stderr)
            print("Ejecuta este script en una máquina con acceso normal a internet.",
                  file=sys.stderr)
            sys.exit(1)
        if not links:
            print("No hay enlaces .zip en el HTML (la página se pinta con JavaScript). "
                  "Usa --claves TTYYYYMM_MUNI …", file=sys.stderr)
            sys.exit(1)
        if args.tipos:
            links = [(u, f) for u, f in links if f[:2] in args.tipos]

    print(f"{len(links)} ZIP(s) → {dest.resolve()}\n")

    ok = skipped = errors = 0
    for i, (url, filename) in enumerate(links, 1):
        nombre = TIPO_NOMBRES.get(filename[:2], f"tipo-{filename[:2]}")
        print(f"[{i}/{len(links)}] {nombre.upper()} — {filename}")
        try:
            if download_zip(session, url, dest, filename):
                ok += 1
            else:
                skipped += 1
        except requests.RequestException as e:
            print(f"  [ERROR] {e}")
            errors += 1
        if i < len(links):
            time.sleep(args.delay)

    print(f"\nResumen: {ok} descargados, {skipped} ya existían, {errors} errores")
    print(f"Ficheros en: {dest.resolve()}")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
