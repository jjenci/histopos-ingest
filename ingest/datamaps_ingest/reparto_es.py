"""Reglas de reparto de las elecciones españolas que no son el Congreso (sin BD).

Sirven para VALIDAR: los escaños de verdad son siempre los que publica el
Ministerio en el fichero 08 (Senado, europeas) o 06/12 (municipales). Si el
algoritmo no reproduce el fichero, se dice; si la suma de escaños de una
circunscripción no da su magnitud, se aborta (eso no lo explica un sorteo).

- Senado (LOREG 165-166): voto limitado. Cada elector vota a M-1 candidatos (o a 1
  en las islas pequeñas) y salen los M más votados de la circunscripción.
- Europeas (LOREG 214-216): D'Hondt sin barrera, circunscripción única.
- Municipales (LOREG 179-180): D'Hondt con barrera del 5 % de los válidos del
  municipio; concejales por población. Menos de 250 habitantes: listas abiertas
  (LOREG 184), cada elector vota a 4 (100-250) o 2 (hasta 100) candidatos.

Los D'Hondt de la casa están en `dhondt.py` (y en la app, `web/lib/dhondt.ts`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .dhondt import dhondt

__all__ = [
    "MAGNITUD_ISLAS_SENADO",
    "Elegidos",
    "concejales_loreg_179",
    "dhondt",
    "magnitud_senado",
    "votos_por_elector_municipal",
    "voto_limitado",
]

#: Barrera de las municipales (LOREG 180), sobre votos válidos del municipio.
UMBRAL_MUNICIPALES = 0.05

#: Circunscripciones insulares del Senado: código provincia + distrito del fichero
#: 07/08 → (escaños, votos por elector). LOREG 165.3-4.
MAGNITUD_ISLAS_SENADO: dict[str, tuple[int, int]] = {
    "071": (3, 2),  # Mallorca
    "072": (1, 1),  # Menorca
    "073": (1, 1),  # Eivissa-Formentera
    "351": (3, 2),  # Gran Canaria
    "352": (1, 1),  # Lanzarote (con La Graciosa)
    "353": (1, 1),  # Fuerteventura
    "384": (3, 2),  # Tenerife
    "385": (1, 1),  # La Palma
    "386": (1, 1),  # La Gomera
    "387": (1, 1),  # El Hierro
}

#: Ceuta y Melilla eligen 2 senadores cada una con 2 votos por elector (LOREG 165.4).
CIUDADES_AUTONOMAS = ("51", "52")


def magnitud_senado(provincia: str, distrito: str = "9") -> tuple[int, int]:
    """(escaños, votos por elector) de una circunscripción del Senado.

    `distrito` es el del fichero 07/08: '9' = la provincia entera, '1'..'7' = isla."""
    if distrito != "9":
        clave = f"{provincia}{distrito}"
        if clave not in MAGNITUD_ISLAS_SENADO:
            raise ValueError(f"circunscripción insular desconocida: {clave}")
        return MAGNITUD_ISLAS_SENADO[clave]
    if provincia in CIUDADES_AUTONOMAS:
        return 2, 2
    return 4, 3


def concejales_loreg_179(poblacion: int) -> int:
    """Concejales de un ayuntamiento por su población de derecho (LOREG 179.1).

    Hasta 100 residentes, 3; 101-250, 5; 251-1.000, 7; 1.001-2.000, 9; 2.001-5.000,
    11; 5.001-10.000, 13; 10.001-20.000, 17; 20.001-50.000, 21; 50.001-100.000, 25.
    De 100.001 en adelante, uno más por cada 100.000 residentes o fracción, y otro si
    el resultado es par."""
    if poblacion < 0:
        raise ValueError("población negativa")
    for tope, concejales in (
        (100, 3), (250, 5), (1_000, 7), (2_000, 9), (5_000, 11),
        (10_000, 13), (20_000, 17), (50_000, 21), (100_000, 25),
    ):
        if poblacion <= tope:
            return concejales
    n = 25 + -(-(poblacion - 100_000) // 100_000)
    return n + 1 if n % 2 == 0 else n


def votos_por_elector_municipal(poblacion: int) -> int | None:
    """Votos por elector en las listas abiertas (LOREG 184): 4 entre 100 y 250
    habitantes, 2 hasta 100. None = municipio de lista cerrada (D'Hondt)."""
    if poblacion > 250:
        return None
    return 2 if poblacion <= 100 else 4


@dataclass(frozen=True)
class Elegidos:
    """Lo que da el voto limitado: los elegidos y si el último puesto está empatado
    (entonces la ley decide por sorteo y el algoritmo no puede saberlo)."""

    elegidos: frozenset[str]
    empate: bool


def voto_limitado(votos_por_candidato: Mapping[str, int], escanos: int) -> Elegidos:
    """Los `escanos` candidatos más votados (Senado). Orden estable por código en
    caso de empate, marcado en `empate` si el corte cae dentro de un empate."""
    if escanos <= 0 or not votos_por_candidato:
        return Elegidos(frozenset(), False)
    orden = sorted(votos_por_candidato.items(), key=lambda kv: (-kv[1], kv[0]))
    elegidos = frozenset(c for c, _ in orden[:escanos])
    empate = (
        len(orden) > escanos and orden[escanos - 1][1] == orden[escanos][1]
    )
    return Elegidos(elegidos, empate)
