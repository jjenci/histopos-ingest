"""Geometría del seccionado censal del INE (cartografía digital).

INE «Cartografía digital. Seccionado censal», un shapefile por vintage anual con
el atributo `CUSEC` (= provincia(2)+municipio(3)+distrito(2)+sección(3) = 10 dígitos),
en ETRS89/UTM (EPSG:25830). Lo reproyectamos a EPSG:4326 para casar con el resto de
geometrías (es-atlas).

Descarga:
  https://www.ine.es/prodyser/cartografia/seccionado_<AÑO>.zip

Caveat de vintage: los límites de sección se consolidan ~1 vez al año. Las secciones de
elecciones antiguas pueden no casar con la vintage cargada → esas secciones quedan sin
geometría (hueco en el mapa), pero su dato (votos/censo) se carga igual.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import geopandas as gpd
import requests
from shapely.geometry import MultiPolygon

from .esatlas import Feature

URL_TEMPLATE = "https://www.ine.es/prodyser/cartografia/seccionado_{anio}.zip"


def _download(anio: int, cache_dir: Path, url: str | None = None) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"seccionado_{anio}.zip"
    if not path.exists():
        resp = requests.get(url or URL_TEMPLATE.format(anio=anio), timeout=600)
        resp.raise_for_status()
        path.write_bytes(resp.content)
    return path


def _shp_entry(zip_path: Path) -> str:
    """Nombre de la entrada .shp dentro del zip del seccionado."""
    with zipfile.ZipFile(zip_path) as zf:
        shps = [n for n in zf.namelist() if n.lower().endswith(".shp")]
    if not shps:
        raise ValueError(f"No hay .shp dentro de {zip_path}")
    return shps[0]


def fetch_secciones(cache_dir: Path, anio: int = 2023, url: str | None = None) -> list[Feature]:
    """Devuelve las secciones censales como Feature(codigo=CUSEC, nombre, geom@4326)."""
    zip_path = _download(anio, cache_dir, url)
    shp = _shp_entry(zip_path)
    gdf = gpd.read_file(f"zip://{zip_path}!{shp}")
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:25830")          # ETRS89/UTM 30N (el .prj del INE)
    gdf = gdf.to_crs("EPSG:4326")

    out: list[Feature] = []
    for _, row in gdf.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        if geom.geom_type == "Polygon":
            geom = MultiPolygon([geom])
        cusec = str(row.get("CUSEC") or "").strip()
        if len(cusec) != 10:
            continue
        nmun = str(row.get("NMUN") or "").strip()
        cdis = str(row.get("CDIS") or "").strip()
        csec = str(row.get("CSEC") or "").strip()
        nombre = f"{nmun} — distrito {cdis} sección {csec}".strip(" —")
        out.append(Feature(codigo=cusec, nombre=nombre, geom=geom))
    return out
