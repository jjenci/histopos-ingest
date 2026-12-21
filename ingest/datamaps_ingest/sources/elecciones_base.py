"""Contrato común de los adaptadores de elecciones genéricas (sin BD).

Cada país es un módulo `sources/<cc>_elecciones.py` que cumple `FuenteElecciones`:
sabe qué elecciones existen, cómo descargar sus ficheros oficiales y cómo
convertirlos en listas planas —circunscripciones, partidos, filas de resultado y,
si la fuente la da, participación— que el cargador común (`elecciones_load`) vuelca
en `elections.jurisdiccion / circunscripcion / resultado / participacion`
(migraciones 117 y 178).

Decisiones que comparten todos los países:

- La **circunscripción** es una entidad de `geo.entidad`. Si ya existe (un
  distrito portugués, un kraj checo, un Land alemán: todos tienen `iso_3166_2`),
  se le cuelga un código secundario y NO se crea otra entidad. Si no existe (un
  Wahlkreis, una circonscription, un collegio) se crea con `origen_modelo =
  'elections.circunscripcion'` y `codigo_legacy = '<esquema>:<codigo>'`.
- `tier` 1 = distrito (uninominal / la circunscripción que elige), 2 = nivel de
  lista en los sistemas mixtos (Zweitstimme alemana por Land, plurinominali
  italianos). Los proporcionales puros solo usan el 1.
- `vuelta` 1 salvo doble vuelta (Francia). `preferencia` queda para STV/IRV.
- El **partido** es la sigla tal y como la publica la fuente, dentro de su
  jurisdicción (`partido.jurisdiccion_id`). Unificar siglas entre años es
  curación posterior vía `canonico_id`, no cosa del adaptador.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Protocol

from ..net import PoliteSession

#: Codificaciones que se prueban, en orden, al leer un CSV oficial.
ENCODINGS_CSV = ("utf-8-sig", "cp1252", "cp1250", "latin-1")


class ValidacionError(RuntimeError):
    """Los datos parseados no cuadran con lo que la elección debería tener
    (número de circunscripciones, suma de escaños…). Se aborta ANTES de cargar."""


@dataclass(frozen=True)
class EleccionMeta:
    """Una elección de una jurisdicción, tal y como entra en `elections.eleccion`."""

    slug: str                 # 'de-bundestag-2025-02-23'
    jurisdiccion_id: str      # 'DE-BT'
    fecha: date
    denominacion: str
    escanos_totales: int
    source_id: str            # raw.raw_sources.source_id de los RESULTADOS
    esquema_circ: str         # esquema de entidad_codigo del tier 1: 'de_wahlkreis_2025'
    vueltas: int = 1
    tipo: str = "generales"
    #: Cuántas circunscripciones de tier 1 debe haber (None = no se comprueba).
    n_circunscripciones: int | None = None
    #: Escaños que debe sumar el tier 1 (None = no se comprueba, p. ej. DE 2025).
    escanos_tier1: int | None = None


@dataclass(frozen=True)
class Circunscripcion:
    codigo: str
    nombre: str
    tier: int = 1
    escanos: int | None = None
    #: Código (en el mismo esquema) de la circunscripción padre, si la fuente lo da.
    codigo_padre: str | None = None
    #: `(esquema, codigo)` de una entidad que YA existe en geo.entidad_codigo
    #: (p. ej. `('iso_3166_2', 'PT-01')`): se reutiliza en vez de crear otra.
    esquema_existente: tuple[str, str] | None = None


@dataclass(frozen=True)
class Partido:
    sigla: str
    nombre: str
    color_hex: str | None = None


@dataclass(frozen=True)
class Fila:
    """Un resultado: votos (y escaños, si la fuente los da) de un partido en una
    circunscripción, en una vuelta y un tier."""

    circ_codigo: str
    sigla: str
    votos: int
    escanos: int | None = None
    vuelta: int = 1
    tier: int = 1


@dataclass(frozen=True)
class Participacion:
    """Censo y participación de una circunscripción en una vuelta y un tier (178:
    `elections.participacion`). Lo que la fuente no dé, None (no todo a la vez)."""

    circ_codigo: str
    censo: int | None = None
    votantes: int | None = None
    votos_validos: int | None = None
    votos_blancos: int | None = None
    votos_nulos: int | None = None
    vuelta: int = 1
    tier: int = 1


@dataclass(frozen=True)
class Descarga:
    """Un fichero bajado de la fuente, con lo que hace falta para el raw lake."""

    url: str
    content: bytes
    content_type: str
    extension: str
    http_status: int | None = 200
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Parseado:
    circunscripciones: list[Circunscripcion]
    partidos: list[Partido]
    filas: list[Fila]
    #: Lo que la fuente dice de sí misma y vale como evidencia de licencia
    #: (la 2ª línea del kerg2 alemán). Vacío si no trae nada.
    evidencia_licencia: str = ""
    #: Censo y participación por circunscripción (178), si la fuente los da. Vacío: ninguna.
    participacion: list[Participacion] = field(default_factory=list)


@dataclass(frozen=True)
class Forma:
    codigo: str
    nombre: str
    #: shapely MultiPolygon/Polygon en WGS84.
    geom: object


class FuenteElecciones(Protocol):
    SOURCE_ID: str
    AGENT_NAME: str
    PARSER_VERSION: str
    JURISDICCION: str
    #: Fuente (raw_sources) de la geometría de circunscripción, o None si la
    #: geometría ya está en el modelo (CGAZ) y no hay nada que bajar.
    SOURCE_ID_GEOMETRIA: str | None

    def elecciones(self) -> dict[int, EleccionMeta]: ...

    def descargar(
        self, session: PoliteSession, anio: int, cache_dir: Path
    ) -> list[Descarga]: ...

    def parse(self, descargas: Sequence[Descarga], anio: int) -> Parseado: ...

    def descargar_geometria(
        self, session: PoliteSession, anio: int, cache_dir: Path
    ) -> list[Descarga]: ...

    def parse_geometria(self, descargas: Sequence[Descarga], anio: int) -> list[Forma]: ...


# ── Helpers de parseo ────────────────────────────────────────────────────────

def decodificar(content: bytes, encodings: Iterable[str] = ENCODINGS_CSV) -> str:
    """Devuelve el texto probando las codificaciones en orden. latin-1 nunca
    falla, así que siempre devuelve algo: va la última a propósito."""
    ultimo: UnicodeDecodeError | None = None
    for enc in encodings:
        try:
            return content.decode(enc)
        except UnicodeDecodeError as exc:  # noqa: PERF203 — pocos intentos
            ultimo = exc
    assert ultimo is not None
    raise ultimo


def leer_csv(
    content: bytes,
    *,
    sep: str = ";",
    encodings: Iterable[str] = ENCODINGS_CSV,
    saltar: int = 0,
    cabecera_empieza_por: str | None = None,
) -> list[dict[str, str]]:
    """Lee un CSV a diccionarios por cabecera.

    `saltar` descarta las N primeras líneas (preámbulos). `cabecera_empieza_por`
    es la alternativa robusta: se descarta todo hasta la primera línea que empiece
    por ese texto, que pasa a ser la cabecera (el kerg2 alemán trae 8 líneas de
    preámbulo que cambian entre años; la cabecera siempre empieza por `Wahlart`).
    """
    texto = decodificar(content, encodings)
    lineas = texto.splitlines()
    if cabecera_empieza_por is not None:
        for i, linea in enumerate(lineas):
            if linea.lstrip("﻿").startswith(cabecera_empieza_por):
                lineas = lineas[i:]
                break
        else:
            raise ValueError(f"no encuentro la cabecera que empieza por {cabecera_empieza_por!r}")
    elif saltar:
        lineas = lineas[saltar:]
    lector = csv.DictReader(io.StringIO("\n".join(lineas)), delimiter=sep)
    return [{(k or "").strip().lstrip("﻿"): (v or "").strip() for k, v in fila.items()}
            for fila in lector if any((v or "").strip() for v in fila.values())]


_NO_DIGITOS = re.compile(r"[^\d-]")


def entero(s: str | int | float | None) -> int | None:
    """'106983,00' → 106983; '1.234' → 1234; '' → None. Decimales se truncan
    (las fuentes italianas escriben los enteros con ',00')."""
    if s is None:
        return None
    if isinstance(s, int):
        return s
    if isinstance(s, float):
        return int(s)
    t = s.strip()
    if not t or t in {"-", "–"}:
        return None
    # Parte decimal: solo si hay una coma/punto seguido de exactamente 1-2 dígitos al final.
    m = re.fullmatch(r"(-?[\d.\s ]+)[,.](\d{1,2})", t)
    if m:
        t = m.group(1)
    t = _NO_DIGITOS.sub("", t)
    if t in {"", "-"}:
        return None
    return int(t)


def validar(meta: EleccionMeta, parseado: Parseado) -> dict[str, int]:
    """Comprueba lo que la elección debe tener y devuelve los conteos (van a
    `normalization_runs.validations`). Lanza `ValidacionError` si algo no cuadra."""
    circs_t1 = [c for c in parseado.circunscripciones if c.tier == 1]
    codigos = {(c.codigo, c.tier) for c in parseado.circunscripciones}
    conteos = {
        "circunscripciones_tier1": len(circs_t1),
        "circunscripciones": len(parseado.circunscripciones),
        "partidos": len(parseado.partidos),
        "filas": len(parseado.filas),
        "votos": sum(f.votos for f in parseado.filas),
        "escanos_tier1": sum(f.escanos or 0 for f in parseado.filas if f.tier == 1),
        "escanos": sum(f.escanos or 0 for f in parseado.filas),
    }
    problemas: list[str] = []
    if len(codigos) != len(parseado.circunscripciones):
        problemas.append("circunscripciones repetidas (codigo, tier)")
    siglas = {p.sigla for p in parseado.partidos}
    sin_partido = sorted({f.sigla for f in parseado.filas} - siglas)
    if sin_partido:
        problemas.append(f"filas con sigla sin partido: {sin_partido[:8]}")
    sin_circ = sorted({(f.circ_codigo, f.tier) for f in parseado.filas} - codigos)
    if sin_circ:
        problemas.append(f"filas con circunscripcion desconocida: {sin_circ[:8]}")
    if meta.n_circunscripciones is not None and len(circs_t1) != meta.n_circunscripciones:
        problemas.append(
            f"{len(circs_t1)} circunscripciones de tier 1, se esperaban {meta.n_circunscripciones}"
        )
    if meta.escanos_tier1 is not None and conteos["escanos_tier1"] != meta.escanos_tier1:
        problemas.append(
            f"tier 1 suma {conteos['escanos_tier1']} escaños, se esperaban {meta.escanos_tier1}"
        )
    if any(f.votos < 0 for f in parseado.filas):
        problemas.append("votos negativos")
    if problemas:
        raise ValidacionError(f"{meta.slug}: " + "; ".join(problemas))
    return conteos


def slug_eleccion(cc: str, camara: str, fecha: date) -> str:
    return f"{cc.lower()}-{camara}-{fecha.isoformat()}"
