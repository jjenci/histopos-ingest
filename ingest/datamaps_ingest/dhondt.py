"""Algoritmo D'Hondt. Misma lógica (en TS) en web/lib/dhondt.ts.

La barrera del 3% en Congreso es POR CIRCUNSCRIPCIÓN sobre votos válidos
(candidaturas + blancos), no sobre votos totales.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reparto:
    candidatura_id: str
    escanos: int


def dhondt(
    votos_por_candidatura: dict[str, int],
    escanos_totales: int,
    votos_validos: int,
    umbral_pct: float = 0.03,
) -> dict[str, int]:
    """Asigna escaños por D'Hondt sobre las candidaturas que superan el umbral."""
    if escanos_totales <= 0 or not votos_por_candidatura:
        return {k: 0 for k in votos_por_candidatura}
    umbral = umbral_pct * votos_validos
    elegibles = {k: v for k, v in votos_por_candidatura.items() if v >= umbral}
    if not elegibles:
        return {k: 0 for k in votos_por_candidatura}
    # Generamos (cociente, candidatura) y nos quedamos con los N mayores.
    cocientes: list[tuple[float, str]] = []
    for cand, votos in elegibles.items():
        for divisor in range(1, escanos_totales + 1):
            cocientes.append((votos / divisor, cand))
    cocientes.sort(key=lambda x: x[0], reverse=True)
    asignados: dict[str, int] = {k: 0 for k in votos_por_candidatura}
    for _, cand in cocientes[:escanos_totales]:
        asignados[cand] += 1
    return asignados
