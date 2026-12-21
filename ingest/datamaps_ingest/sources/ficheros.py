"""Piezas comunes de las fuentes de ÍNDICES ANUALES EN FICHERO por país (PNUD, ONU DESA,
WIPO GII, Transparencia Internacional).

Las cuatro publican un fichero (CSV o XLSX) con una fila por país y un valor por año, y
las cuatro acaban en el mismo molde: una serie por país con observaciones anuales. Lo que
cambia entre ellas —cómo se localiza el fichero, qué columnas se leen, qué se descarta por
licencia— vive en cada módulo; aquí solo lo que es idéntico.

Regla común: **el blob del raw lake es lo que de verdad se ingiere**. Cada módulo recorta el
fichero ANTES de guardarlo (sin las columnas o filas de terceros que no se publican) y lo
transcribe a un formato estable byte a byte, de modo que dos capturas del mismo fichero dan
el mismo `snapshot_hash`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession

_CACHE: dict[str, PoliteResponse] = {}


def descargar_una_vez(session: PoliteSession, url: str) -> PoliteResponse:
    """GET con caché por proceso: el catálogo pide varias series del mismo fichero."""
    resp = _CACHE.get(url)
    if resp is None:
        resp = session.get(url)
        _CACHE[url] = resp
    return resp


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def json_estable(doc: dict) -> bytes:
    """JSON determinista (claves ordenadas, sin espacios): base de la idempotencia."""
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def sintetica(url: str, resp: PoliteResponse, content: bytes) -> PoliteResponse:
    """Respuesta cuyo `content` es el blob recortado, no lo que devolvió el servidor."""
    return PoliteResponse(url=url, status=resp.status, content=content, headers=resp.headers)


def numero(texto: str | None) -> float | None:
    """Valor numérico o `None` si la celda está vacía o es un marcador de «sin dato»."""
    if texto is None:
        return None
    t = texto.strip()
    if not t or t in {"..", "…", "NA", "n/a", "-"}:
        return None
    try:
        return float(t)
    except ValueError:
        return None


@dataclass(frozen=True)
class AnualDato:
    anyo: int
    periodo_codigo: str        # 'A'
    periodo: str               # str(anyo)
    valor: float | None
    tipo_dato: str             # vacío: estos ficheros no marcan provisional/estimado
    fecha: date | None         # None: dato anual sin fecha de referencia exacta


@dataclass
class AnualSerie:
    cod: str                   # serie_externa única en el proveedor: '{clave}.{código}'
    nombre: str
    unidad: str
    nivel: str                 # 'pais'
    codigo_ine: str | None     # ISO 3166-1 alpha-3 (join a world.country.iso_a3)
    metadata: dict[str, str]
    datos: list[AnualDato] = field(default_factory=list)


def dato_anual(anyo: int, valor: float) -> AnualDato:
    return AnualDato(anyo=anyo, periodo_codigo="A", periodo=str(anyo), valor=valor,
                     tipo_dato="", fecha=None)
