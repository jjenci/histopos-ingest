"""Fuente ONU DESA — International Migrant Stock 2024 (stock de migrantes por país de destino).

Fichero: ``undesa_pd_2024_ims_stock_by_sex_and_destination.xlsx`` (un.org, 0,5 MB), hoja
``Table 1``: stock de migrantes internacionales a mitad de año, ambos sexos / hombres /
mujeres, 1990-2024 (1990, 1995, … 2020 y 2024). Licencia **CC BY 3.0 IGO**, declarada dentro
del propio libro («Copyright © 2024 by United Nations, made available under a Creative
Commons license CC BY 3.0 IGO»).

La clave territorial NO es ISO: es el código **M49** numérico (``Location code``). La hoja
mezcla países con agregados (Mundo 900, regiones 1833…, grupos de ingreso…): la traducción
M49 → ISO-3 la hace `admitir` con ``world.country.iso_num`` y todo lo que no casa se filtra.

``serie_externa``: ``total`` | ``hombres`` | ``mujeres`` (bloque de columnas de la hoja).

La hoja ``Table 3`` del mismo libro trae el stock como % de la población total del país de
destino, con idéntica disposición (mismos años y bloques): ``serie_externa`` =
``pct_total`` | ``pct_hombres`` | ``pct_mujeres``. El blob lleva las dos hojas (``filas`` y
``filas_pct``).
"""

from __future__ import annotations

import json

from ..net import PoliteResponse, PoliteSession
from . import ficheros, xlsx
from .ficheros import AnualSerie

URL = (
    "https://www.un.org/development/desa/pd/sites/www.un.org.development.desa.pd/files/"
    "undesa_pd_2024_ims_stock_by_sex_and_destination.xlsx"
)
HOJA = "Table 1"
HOJA_PCT = "Table 3"
PREFIJO_PCT = "pct_"
ANYOS = (1990, 1995, 2000, 2005, 2010, 2015, 2020, 2024)

# Primera columna de cada bloque de la hoja (8 años seguidos por bloque).
BLOQUES = {"total": 5, "hombres": 13, "mujeres": 21}
COL_CODIGO, COL_NOMBRE = 4, 1


def transcribir_hoja(filas: list[list[str | None]], hoja: str = HOJA) -> list[list[str | None]]:
    cab = next((i for i, f in enumerate(filas)
                if len(f) > COL_CODIGO and (f[COL_CODIGO] or "").strip() == "Location code"),
               None)
    if cab is None:
        raise RuntimeError(f"ONU DESA: la hoja {hoja!r} no tiene columna 'Location code'")
    esperado = [str(a) for a in ANYOS]
    for bloque, c0 in BLOQUES.items():
        leido = [(filas[cab][c0 + k] if len(filas[cab]) > c0 + k else None) for k in range(8)]
        if [(x or "").strip() for x in leido] != esperado:
            raise RuntimeError(f"ONU DESA: el bloque {bloque!r} no trae los años {esperado}")
    # Los títulos de bloque (fila de arriba) confirman qué sexo es cada uno.
    titulos = next((f for f in filas[:cab]
                     if len(f) > BLOQUES["total"] and "both sexes" in (f[BLOQUES["total"]] or "")),
                    [])
    for bloque, palabra in (("total", "both sexes"), ("hombres", "males"), ("mujeres", "females")):
        c0 = BLOQUES[bloque]
        if len(titulos) <= c0 or palabra not in (titulos[c0] or ""):
            raise RuntimeError(f"ONU DESA: el bloque {bloque!r} no es '{palabra}'")
    datos = []
    for f in filas[cab + 1:]:
        codigo = (f[COL_CODIGO] if len(f) > COL_CODIGO and f[COL_CODIGO] else "").strip()
        if not codigo.isdigit():
            continue
        celdas = [(f[c0 + k] if len(f) > c0 + k else None)
                  for c0 in BLOQUES.values() for k in range(8)]
        datos.append([codigo.zfill(3), (f[COL_NOMBRE] or "").strip(), *celdas])
    return datos


def transcribir(filas: list[list[str | None]], *, url: str, sha256: str,
                filas_pct: list[list[str | None]] | None = None) -> dict:
    doc = {"url": url, "sha256": sha256, "hoja": HOJA, "anyos": list(ANYOS),
           "bloques": list(BLOQUES), "filas": transcribir_hoja(filas, HOJA)}
    if filas_pct is not None:
        doc["hoja_pct"] = HOJA_PCT
        doc["filas_pct"] = transcribir_hoja(filas_pct, HOJA_PCT)
    return doc


def fetch_datos(session: PoliteSession) -> tuple[str, PoliteResponse, dict]:
    resp = ficheros.descargar_una_vez(session, URL)
    doc = transcribir(xlsx.leer_hoja(resp.content, nombre=HOJA), url=URL,
                      sha256=ficheros.sha256(resp.content),
                      filas_pct=xlsx.leer_hoja(resp.content, nombre=HOJA_PCT))
    blob = ficheros.json_estable(doc)
    return URL, ficheros.sintetica(URL, resp, blob), json.loads(blob)


def parse_datos(
    payload: dict, bloque: str, *, nombre: str = "", unidad: str = ""
) -> list[AnualSerie]:
    """Una serie por código M49 (``codigo_ine`` = M49 de 3 cifras hasta que `admitir` lo
    traduce a ISO-3)."""
    clave = "filas"
    base = bloque
    if bloque.startswith(PREFIJO_PCT):
        clave, base = "filas_pct", bloque[len(PREFIJO_PCT):]
    if base not in BLOQUES:
        raise ValueError(f"ONU DESA: bloque {bloque!r} desconocido; hay {sorted(BLOQUES)} "
                         f"y los mismos con prefijo {PREFIJO_PCT!r}")
    if clave not in payload:
        raise RuntimeError(f"ONU DESA: el blob no trae la hoja de porcentajes ({HOJA_PCT!r})")
    pos = 2 + list(BLOQUES).index(base) * 8
    anyos = payload["anyos"]
    series = []
    for fila in payload[clave]:
        m49, pais = fila[0], fila[1]
        datos = [ficheros.dato_anual(a, v) for a, t in zip(anyos, fila[pos:pos + 8], strict=False)
                 if (v := ficheros.numero(t)) is not None]
        if datos:
            series.append(
                AnualSerie(cod=f"{bloque}.{m49}",
                           nombre=f"{nombre} · {pais}" if pais else nombre, unidad=unidad,
                           nivel="pais", codigo_ine=m49, metadata={}, datos=datos)
            )
    return sorted(series, key=lambda s: s.cod)
