"""Fuente INE — API JSON (Tempus3 / wstempus), sin clave.

Endpoint: https://servicios.ine.es/wstempus/js/{idioma}/{FUNCION}/{input}

Estrategia anti-bloqueo: se piden **tablas** completas (`DATOS_TABLA`), no series
sueltas. Una sola petición trae todas las series de una tabla (p.ej. todas las
CCAA), reduciendo drásticamente el nº de llamadas. La captura va por
`net.PoliteSession` (rate-limit + backoff). El INE no publica límite numérico,
pero protege la infraestructura ante ráfagas; este patrón es deliberadamente
conservador.

El parser convierte cada serie de la respuesta en una `IneSerie` con:
  * código y nombre de la serie (la "fuente" de cada dato),
  * dimensión territorial detectada (nivel + código INE),
  * variables no territoriales (para metadata),
  * lista de observaciones (`IneDato`: periodo canónico, año, valor…).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from ..pipeline import CatalogEntry, Huella, SinSoporte, forma_json, hash_huella

BASE_URL = "https://servicios.ine.es/wstempus/js/ES"

# Nombres (normalizados, sin tildes/minúsculas) de variables territoriales del
# INE → nivel canónico. Se detecta por "contiene".
_TERRITORIAL_HINTS: tuple[tuple[str, str], ...] = (
    ("municipio", "municipio"),
    ("provincia", "provincia"),
    ("comunidad", "ccaa"),            # "Comunidades y Ciudades Autónomas"
    ("ccaa", "ccaa"),
    ("totales territoriales", "nacional"),
    ("total nacional", "nacional"),
    ("nacional", "nacional"),
)


def _strip_accents(text: str) -> str:
    trans = str.maketrans("áéíóúüñÁÉÍÓÚÜÑ", "aeiouunAEIOUUN")
    return text.translate(trans)


def _norm(text: str) -> str:
    return _strip_accents((text or "").strip().lower())


def _meta_get(meta: dict, *keys: str) -> str:
    """Lee una clave de un objeto MetaData tolerando los prefijos T3_/FK_."""
    for key in keys:
        if key in meta and meta[key] is not None:
            return str(meta[key])
    return ""


@dataclass(frozen=True)
class IneDato:
    anyo: int
    periodo_codigo: str        # 'A', 'M12', 'T3'… tal cual lo da el INE
    periodo: str               # etiqueta canónica '2025' | '2025-M12' | '2025-T3'
    valor: float | None
    tipo_dato: str
    fecha: date | None


@dataclass
class IneSerie:
    cod: str                   # COD de la serie (identificador en el proveedor)
    nombre: str
    unidad: str
    nivel: str                 # nacional|ccaa|provincia|municipio|desconocido
    codigo_ine: str | None     # None para nacional
    metadata: dict[str, str]  # variables no territoriales {Variable: Nombre}
    datos: list[IneDato] = field(default_factory=list)


def _build_periodo(anyo: int, periodo_codigo: str) -> str:
    code = (periodo_codigo or "").strip().upper()
    if not code or code in {"A", "A1"}:
        return str(anyo)
    return f"{anyo}-{code}"


def _parse_fecha(raw: str | None) -> date | None:
    if not raw:
        return None
    # Formato INE: '2025-12-01T00:00:00.000+01:00' → tomamos la parte de fecha.
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _classify_territory(meta_list: list[dict]) -> tuple[str, str | None, dict[str, str]]:
    """De la MetaData de una serie deriva (nivel, codigo_ine, metadata).

    `metadata` son las variables NO territoriales (Sexo, Grupo, Tipo de dato…)
    que se guardan como metadata de la serie para poder filtrar en explotación.
    """
    nivel = "desconocido"
    codigo: str | None = None
    found_territorial = False
    dims: dict[str, str] = {}

    for meta in meta_list:
        variable = _meta_get(meta, "T3_Variable", "Variable", "Nombre_Variable")
        valor_nombre = _meta_get(meta, "Nombre")
        valor_codigo = _meta_get(meta, "Codigo")
        var_norm = _norm(variable)

        detected = None
        for hint, lvl in _TERRITORIAL_HINTS:
            if hint in var_norm:
                detected = lvl
                break

        if detected is not None and not found_territorial:
            found_territorial = True
            code = (valor_codigo or "").strip()
            # Código '00' (o vacío) dentro de una variable subnacional = total
            # nacional agregado de esa tabla.
            if code in {"", "00"} or detected == "nacional":
                nivel = "nacional"
                codigo = None
            else:
                nivel = detected
                codigo = code
        else:
            # Variable no territorial → dimensión de la serie.
            if variable:
                dims[variable] = valor_nombre

    return nivel, codigo, dims


# Separador de los filtros por metadato en `serie_externa`: `'70177|Índices y
# Tasas=Índice|TOTALES VARIABLES CNAE=Total industria'`. Se elige '|' porque los
# NOMBRES de variable del INE llevan espacios, tildes y comas, pero no barras.
SEP_FILTRO = "|"


def parse_serie_externa(serie_externa: str) -> tuple[str, dict[str, str]]:
    """Parte `'{tabla o serie}|Variable=Valor|…'` en (recurso, filtros).

    El recurso es lo único que viaja a la API; los filtros los aplica
    `IneSource.admitir` sobre la `metadata` de cada serie. Van en el
    identificador (y no en una columna aparte) por lo mismo que en Eurostat:
    la misma tabla con dos filtros distintos son dos recursos del catálogo.
    """
    partes = [p.strip() for p in serie_externa.split(SEP_FILTRO)]
    recurso, filtros = partes[0], {}
    if not recurso:
        raise ValueError(f"serie_externa del INE vacía: {serie_externa!r}")
    for parte in partes[1:]:
        clave, sep, valor = parte.partition("=")
        if not sep or not clave.strip() or not valor.strip():
            raise ValueError(
                f"Filtro del INE mal formado en {serie_externa!r}: {parte!r}. "
                f"Formato: TABLA{SEP_FILTRO}Variable=Valor"
            )
        filtros[clave.strip()] = valor.strip()
    return recurso, filtros


def parse_tabla(payload: list[dict]) -> list[IneSerie]:
    """Convierte la respuesta JSON de DATOS_TABLA en una lista de `IneSerie`."""
    series: list[IneSerie] = []
    for raw_serie in payload:
        meta_list = raw_serie.get("MetaData") or []
        nivel, codigo, dims = _classify_territory(meta_list)

        datos: list[IneDato] = []
        for d in raw_serie.get("Data") or []:
            anyo = int(d.get("Anyo")) if d.get("Anyo") is not None else 0
            periodo_codigo = _meta_get(d, "T3_Periodo", "FK_Periodo", "Periodo")
            valor = d.get("Valor")
            datos.append(
                IneDato(
                    anyo=anyo,
                    periodo_codigo=periodo_codigo,
                    periodo=_build_periodo(anyo, periodo_codigo),
                    valor=float(valor) if valor is not None else None,
                    tipo_dato=_meta_get(d, "T3_TipoDato", "Tipo_Dato"),
                    fecha=_parse_fecha(d.get("Fecha")),
                )
            )

        series.append(
            IneSerie(
                cod=str(raw_serie.get("COD") or "").strip(),
                nombre=str(raw_serie.get("Nombre") or "").strip(),
                unidad=_meta_get(raw_serie, "T3_Unidad", "Unidad", "Nombre_Unidad"),
                nivel=nivel,
                codigo_ine=codigo,
                metadata=dims,
                datos=datos,
            )
        )
    return series


def tabla_url(table_id: str, *, nult: int | None = None, tip: str = "AM") -> str:
    """URL de DATOS_TABLA. `tip='AM'` = formato amigable + metadatos."""
    url = f"{BASE_URL}/DATOS_TABLA/{table_id}?tip={tip}"
    if nult is not None:
        url += f"&nult={nult}"
    return url


def serie_url(cod: str, *, nult: int | None = None, tip: str = "AM") -> str:
    """URL de DATOS_SERIE para una serie individual por su COD."""
    url = f"{BASE_URL}/DATOS_SERIE/{cod}?tip={tip}"
    if nult is not None:
        url += f"&nult={nult}"
    return url


def fetch_tabla(
    session: PoliteSession,
    table_id: str,
    *,
    nult: int | None = None,
    tip: str = "AM",
) -> tuple[str, PoliteResponse, list[dict]]:
    """Descarga (educadamente) una tabla del INE. Devuelve (url, resp, json)."""
    url = tabla_url(table_id, nult=nult, tip=tip)
    resp = session.get(url)
    payload = json.loads(resp.content.decode("utf-8"))
    if isinstance(payload, dict):  # el INE envuelve errores en un objeto
        raise RuntimeError(f"INE tabla {table_id}: respuesta inesperada {payload!r}")
    return url, resp, payload


def fetch_serie(
    session: PoliteSession,
    cod: str,
    *,
    nult: int | None = None,
    tip: str = "AM",
) -> tuple[str, PoliteResponse, list[dict]]:
    """Descarga una serie individual. Devuelve (url, resp, [json]) homogéneo con
    `fetch_tabla` (lista de series, aquí de longitud 1) para reusar el parser."""
    url = serie_url(cod, nult=nult, tip=tip)
    resp = session.get(url)
    payload = json.loads(resp.content.decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"INE serie {cod}: respuesta inesperada {payload!r}")
    return url, resp, [payload]


# ── Vigilancia (S1): ¿ha publicado algo nuevo el INE? ─────────────────────────


def _ultimo_dato(serie: dict) -> str:
    datos = serie.get("Data") or []
    if not datos:
        return ""
    d = datos[-1]
    return f"{d.get('Fecha') or d.get('Anyo') or ''}|{d.get('Valor')}"


def huella_recursos(session: PoliteSession, entradas: Sequence[CatalogEntry]) -> Huella:
    """Pide el ÚLTIMO dato (`nult=1`) de cada tabla o serie del catálogo.

    La huella de un recurso es el hash de `(COD, Fecha del último dato, Valor)` de todas
    sus series: cambia cuando el INE publica un periodo nuevo o revisa el último valor.
    La forma es el conjunto de `COD` que devuelve: cambia si aparece o desaparece una
    serie de la tabla (p. ej. un municipio nuevo). Una petición por recurso, con el
    rate-limit de `PoliteSession`.

    No es la `ultima_modificacion` de la MetaData del INE (otra llamada por tabla, y no
    se ha comprobado que cubra las correcciones): el dato mismo es la fuente más fiable.
    """
    recursos: dict[str, str] = {}
    for e in entradas:
        recurso, _ = parse_serie_externa(e.serie_externa)
        recursos.setdefault(recurso, "serie" if e.tipo == "serie" else "tabla")
    if not recursos:
        raise SinSoporte("el INE no tiene entradas en series_catalog.csv")

    por_serie: dict[str, str] = {}
    formas: dict[str, str] = {}
    for recurso, tipo in sorted(recursos.items()):
        if tipo == "serie":
            _, _, payload = fetch_serie(session, recurso, nult=1)
        else:
            _, _, payload = fetch_tabla(session, recurso, nult=1)
        lineas = sorted(f"{s.get('COD')}|{_ultimo_dato(s)}" for s in payload)
        por_serie[recurso] = hash_huella(*lineas)
        formas[recurso] = hash_huella(*sorted(str(s.get("COD")) for s in payload))[:16]
    valor = hash_huella(*(f"{k}={v}" for k, v in sorted(por_serie.items())))
    return Huella(
        metodo="api_fecha", valor=valor, por_serie=por_serie, forma=forma_json(formas),
        http_status=200, detalle={"recursos": len(recursos)},
    )
