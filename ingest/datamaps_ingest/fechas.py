"""Fechas con años astronómicos, para todo lo que llega antes del año 1.

POR QUE NO `datetime.date`. No admite años < 1, y el mapa histórico empieza en el 3000
a. C.: el cargador de OpenHistoricalMap perdía las fechas de la República romana, Cartago
o Uruk (`precision='unknown'`, que el mapa no pinta). Aquí una fecha es (año, mes, día)
con AÑO ASTRONÓMICO —el convenio ISO 8601 que documenta OHM: `0000` es el 1 a. C. y
`-0001` el 2 a. C.— y se pasa a Postgres como texto `'YYYY-MM-DD BC'`, que sí los admite.

El `date` de Postgres no baja del 4713 a. C.: lo anterior se acota a `ANIO_MINIMO` (el
4700 a. C.). Para un mapa cuya cinta empieza en el 3000 a. C. es la misma respuesta.
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass

#: El año astronómico más antiguo que se guarda (4700 a. C.). Ver el docstring.
ANIO_MINIMO = -4699


def fecha_pg(anio: int, mes: int = 1, dia: int = 1) -> str:
    """Un día en el texto que Postgres entiende, con años astronómicos.

    >>> fecha_pg(1453, 5, 29)
    '1453-05-29'
    >>> fecha_pg(-752, 4, 21)
    '0753-04-21 BC'
    >>> fecha_pg(-6999)
    '4700-01-01 BC'
    """
    if anio < ANIO_MINIMO:
        anio, mes, dia = ANIO_MINIMO, 1, 1
    if anio >= 1:
        return f"{anio:04d}-{mes:02d}-{dia:02d}"
    return f"{1 - anio:04d}-{mes:02d}-{dia:02d} BC"


def _ultimo_dia(anio: int, mes: int) -> int:
    # `calendar` no admite años < 1; el calendario proléptico se repite cada 400 años.
    return calendar.monthrange(anio if anio >= 1 else anio % 400 + 400, mes)[1]


def ultimo_dia(anio: int, mes: int) -> int:
    """Días del mes en el calendario gregoriano proléptico (años astronómicos)."""
    return _ultimo_dia(anio, mes)


def _a_ordinal(y: int, m: int, d: int) -> int:
    """Días desde 1970-01-01 (algoritmo `days_from_civil`, válido para años negativos)."""
    y -= m <= 2
    era = y // 400  # Python redondea hacia abajo: no hace falta el ajuste de C
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _de_ordinal(z: int) -> tuple[int, int, int]:
    z += 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    return y + (m <= 2), m, d


@dataclass(frozen=True, order=True)
class Fecha:
    """Un día del calendario gregoriano proléptico, con año astronómico."""

    y: int
    m: int = 1
    d: int = 1

    def __post_init__(self) -> None:
        if not 1 <= self.m <= 12 or not 1 <= self.d <= _ultimo_dia(self.y, self.m):
            raise ValueError(f"fecha imposible: {self.y}-{self.m}-{self.d}")

    @classmethod
    def de_ordinal(cls, n: int) -> Fecha:
        return cls(*_de_ordinal(n))

    def ordinal(self) -> int:
        return _a_ordinal(self.y, self.m, self.d)

    def mas(self, dias: int) -> Fecha:
        return Fecha.de_ordinal(self.ordinal() + dias)

    @property
    def recortada(self) -> bool:
        """¿Cae antes de lo que Postgres puede guardar? (se guardará `ANIO_MINIMO`)."""
        return self.y < ANIO_MINIMO

    def pg(self) -> str:
        """Texto para `%s::date`: `'1453-05-29'`, `'0028-01-01 BC'`."""
        return fecha_pg(self.y, self.m, self.d)

    def a_date(self) -> dt.date | None:
        """`datetime.date` para el código que lo necesita; None antes del año 1."""
        if 1 <= self.y <= 9999:
            return dt.date(self.y, self.m, self.d)
        return None

    def __str__(self) -> str:  # pragma: no cover - solo para mensajes
        anio = f"{self.y:05d}" if self.y < 0 else f"{self.y:04d}"
        return f"{anio}-{self.m:02d}-{self.d:02d}"
