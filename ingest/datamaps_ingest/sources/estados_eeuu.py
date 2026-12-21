"""Tabla de cruce de los estados de EE. UU.: FIPS y nombre → ISO 3166-2 (`US-CA`).

Común a las cuatro fuentes por estado de la ficha 7 del plan de fase B (BLS, BEA, CDC y
Census). Los datos por división se guardan a nivel `adm1` con el ISO 3166-2 como código
(migración 136): `indicadores.resolver_entidad` lo casa con su `geo.entidad` por el esquema
alterno `iso_3166_2`, y la app lo traduce al polígono de la cartografía que pinta.

50 estados + Distrito de Columbia, más Puerto Rico, que solo publica el BLS. Las demás áreas
de las fuentes (el total de EE. UU., las regiones del BEA, los territorios sin dato) no están
aquí y el parser de cada fuente las descarta.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

# (FIPS, ISO 3166-2, nombre oficial en inglés)
ESTADOS: tuple[tuple[str, str, str], ...] = (
    ("01", "US-AL", "Alabama"), ("02", "US-AK", "Alaska"), ("04", "US-AZ", "Arizona"),
    ("05", "US-AR", "Arkansas"), ("06", "US-CA", "California"), ("08", "US-CO", "Colorado"),
    ("09", "US-CT", "Connecticut"), ("10", "US-DE", "Delaware"),
    ("11", "US-DC", "District of Columbia"), ("12", "US-FL", "Florida"),
    ("13", "US-GA", "Georgia"), ("15", "US-HI", "Hawaii"), ("16", "US-ID", "Idaho"),
    ("17", "US-IL", "Illinois"), ("18", "US-IN", "Indiana"), ("19", "US-IA", "Iowa"),
    ("20", "US-KS", "Kansas"), ("21", "US-KY", "Kentucky"), ("22", "US-LA", "Louisiana"),
    ("23", "US-ME", "Maine"), ("24", "US-MD", "Maryland"), ("25", "US-MA", "Massachusetts"),
    ("26", "US-MI", "Michigan"), ("27", "US-MN", "Minnesota"), ("28", "US-MS", "Mississippi"),
    ("29", "US-MO", "Missouri"), ("30", "US-MT", "Montana"), ("31", "US-NE", "Nebraska"),
    ("32", "US-NV", "Nevada"), ("33", "US-NH", "New Hampshire"), ("34", "US-NJ", "New Jersey"),
    ("35", "US-NM", "New Mexico"), ("36", "US-NY", "New York"),
    ("37", "US-NC", "North Carolina"), ("38", "US-ND", "North Dakota"), ("39", "US-OH", "Ohio"),
    ("40", "US-OK", "Oklahoma"), ("41", "US-OR", "Oregon"), ("42", "US-PA", "Pennsylvania"),
    ("44", "US-RI", "Rhode Island"), ("45", "US-SC", "South Carolina"),
    ("46", "US-SD", "South Dakota"), ("47", "US-TN", "Tennessee"), ("48", "US-TX", "Texas"),
    ("49", "US-UT", "Utah"), ("50", "US-VT", "Vermont"), ("51", "US-VA", "Virginia"),
    ("53", "US-WA", "Washington"), ("54", "US-WV", "West Virginia"),
    ("55", "US-WI", "Wisconsin"), ("56", "US-WY", "Wyoming"),
    ("72", "US-PR", "Puerto Rico"),
)

POR_FIPS: dict[str, str] = {f: iso for f, iso, _ in ESTADOS}
NOMBRE: dict[str, str] = {iso: n for _, iso, n in ESTADOS}
_POR_NOMBRE: dict[str, str] = {n.lower(): iso for _, iso, n in ESTADOS}
_POR_NOMBRE["washington dc"] = _POR_NOMBRE["washington d.c."] = "US-DC"

#: Los 51 que publican las cuatro fuentes (sin Puerto Rico).
ISO_51: frozenset[str] = frozenset(iso for _, iso, _ in ESTADOS if iso != "US-PR")
ISO_TODOS: frozenset[str] = frozenset(POR_FIPS.values())


def iso_de_nombre(nombre: str | None) -> str | None:
    """ISO 3166-2 de un nombre de estado, tolerando las marcas de nota de los ficheros
    («California 1», «Far West *») y espacios de más. `None` si no es un estado."""
    t = re.sub(r"[\s\d*]+$", "", (nombre or "").strip())
    return _POR_NOMBRE.get(re.sub(r"\s+", " ", t).lower())


def iso_de_fips(fips: str | None) -> str | None:
    """ISO 3166-2 de un FIPS de estado: de 2 cifras (`06`) o el GeoFIPS del BEA (`06000`,
    que viene entre comillas y con un espacio delante). `None` si no es un estado."""
    t = (fips or "").strip().strip('"').strip()
    if len(t) == 5 and t.endswith("000"):
        t = t[:2]
    return POR_FIPS.get(t)


# ── Forma común de las series por estado ──────────────────────────────────────


@dataclass(frozen=True)
class DatoEstado:
    anyo: int
    periodo_codigo: str        # 'A' o 'M01'…'M12'
    periodo: str               # '2024' o '2026-M08'
    valor: float | None
    tipo_dato: str             # 'P' = provisional (BLS); vacío en el resto
    fecha: date | None         # primer día del mes en lo mensual; None en lo anual


@dataclass
class SerieEstado:
    cod: str                   # serie_externa única en el proveedor: '{clave}.{ISO}'
    nombre: str
    unidad: str
    nivel: str                 # 'adm1'
    codigo_ine: str | None     # ISO 3166-2 ('US-CA')
    metadata: dict[str, str]
    datos: list[DatoEstado] = field(default_factory=list)


def dato_anual(anyo: int, valor: float) -> DatoEstado:
    return DatoEstado(anyo=anyo, periodo_codigo="A", periodo=str(anyo), valor=valor,
                      tipo_dato="", fecha=None)


def dato_mensual(anyo: int, mes: int, valor: float, tipo_dato: str = "") -> DatoEstado:
    return DatoEstado(anyo=anyo, periodo_codigo=f"M{mes:02d}", periodo=f"{anyo}-M{mes:02d}",
                      valor=valor, tipo_dato=tipo_dato, fecha=date(anyo, mes, 1))


def serie(
    clave: str, iso: str, datos: list[DatoEstado], *, nombre: str, unidad: str
) -> SerieEstado:
    datos.sort(key=lambda d: (d.anyo, d.periodo))
    return SerieEstado(cod=f"{clave}.{iso}",
                       nombre=f"{nombre} · {NOMBRE[iso]}" if nombre else NOMBRE[iso],
                       unidad=unidad, nivel="adm1", codigo_ine=iso, metadata={}, datos=datos)


def numero(texto: str | None) -> float | None:
    """Valor numérico o `None` para los marcadores de hueco de las cuatro fuentes:
    `---` (CDC), `(NA)`/`(D)`/`(NM)`/`(L)` (BEA), `-` (BLS)."""
    t = (texto or "").strip().replace(",", "")
    if not t or t.startswith("(") or set(t) <= {"-", "."}:
        return None
    try:
        return float(t)
    except ValueError:
        return None
