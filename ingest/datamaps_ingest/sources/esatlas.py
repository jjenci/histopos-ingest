"""Descarga geometrías de es-atlas (TopoJSON, basado en IGN, CC-BY 4.0).

es-atlas: https://github.com/martgnz/es-atlas
Servidos en unpkg: https://unpkg.com/es-atlas/es/<file>.json

Cada feature tiene `id` (código INE) y `properties.name` (nombre oficial).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import requests
from shapely.geometry import MultiPolygon
from shapely.geometry.base import BaseGeometry

#: Versión fijada: `@latest` cambiaba la carga sin que nadie lo decidiera. Una copia
#: de estos tres ficheros vive en ingest/tests/fixtures/esatlas (para CI y para
#: cargar sin red con `ingest-geo --desde-dir`).
ESATLAS_VERSION = "0.6.0"
BASE_URL = f"https://unpkg.com/es-atlas@{ESATLAS_VERSION}/es"
FICHEROS = ("autonomous_regions.json", "provinces.json", "municipalities.json")


@dataclass(frozen=True)
class Feature:
    codigo: str           # código INE (2, 2 o 5 dígitos según nivel)
    nombre: str
    geom: BaseGeometry    # MultiPolygon en SRID 4326


def _download(file: str, cache_dir: Path, desde_dir: Path | None = None) -> Path:
    """Devuelve la ruta local del TopoJSON: de `desde_dir` si se da (sin red), o de la
    caché, descargándolo de unpkg solo si no está."""
    if desde_dir is not None:
        path = Path(desde_dir) / file
        if not path.is_file():
            raise FileNotFoundError(
                f"{path} no existe: --desde-dir espera los tres TopoJSON de es-atlas "
                f"({', '.join(FICHEROS)})"
            )
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / file
    if not path.exists():
        resp = requests.get(f"{BASE_URL}/{file}", timeout=60)
        resp.raise_for_status()
        path.write_bytes(resp.content)
    return path


def _read_layer(path: Path, layer: str) -> list[Feature]:
    """Lee un layer (objects key) de un TopoJSON y devuelve lista de Feature."""
    # GeoPandas/Fiona usan la convención TopoJSON: "TopoJSON:path:layer"
    gdf = gpd.read_file(f"TopoJSON:{path}", layer=layer)
    # es-atlas no incluye CRS; los datos son lon/lat WGS84 (EPSG:4326).
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    out: list[Feature] = []
    for _, row in gdf.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        if geom.geom_type == "Polygon":
            geom = MultiPolygon([geom])
        # En topojson el id va al top-level; fiona lo expone como columna 'id'
        # o lo mete en properties. Probamos varios fallbacks.
        codigo = row.get("id") or row.get("ID") or ""
        if not codigo and hasattr(row, "name"):
            # En último caso, fiona puede haber puesto el id como índice
            codigo = row.name
        nombre = row.get("name") or ""
        out.append(Feature(codigo=str(codigo), nombre=str(nombre), geom=geom))
    return out


def fetch_ccaa(cache_dir: Path, desde_dir: Path | None = None) -> list[Feature]:
    ruta = _download("autonomous_regions.json", cache_dir, desde_dir)
    return _read_layer(ruta, "autonomous_regions")


def fetch_provincias(cache_dir: Path, desde_dir: Path | None = None) -> list[Feature]:
    return _read_layer(_download("provinces.json", cache_dir, desde_dir), "provinces")


def fetch_municipios(cache_dir: Path, desde_dir: Path | None = None) -> list[Feature]:
    return _read_layer(_download("municipalities.json", cache_dir, desde_dir), "municipalities")
