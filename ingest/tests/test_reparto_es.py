"""Reglas de reparto de Senado, europeas y municipales (`reparto_es`), sin BD.

Los escaños esperados son los oficiales (fichero 08 del Ministerio de 2019, recortado
en `fixtures/mir_es_2019_recorte`, ver `test_mir_es.py`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest import reparto_es
from datamaps_ingest.sources import mir_es

FIX = Path(__file__).parent / "fixtures" / "mir_es_2019_recorte"


@pytest.mark.parametrize(("poblacion", "concejales"), [
    (0, 3), (100, 3), (101, 5), (250, 5), (251, 7), (1_000, 7), (1_001, 9),
    (2_001, 11), (5_001, 13), (10_001, 17), (20_001, 21), (50_001, 25), (100_000, 25),
    (100_001, 27),            # 25 + 1 = 26, par → 27
    (200_000, 27),            # 25 + 1 = 26 → 27
    (200_001, 27),            # 25 + 2 = 27
    (3_280_782, 57),          # Madrid: 25 + 32 = 57
    (1_620_343, 41),          # Barcelona 2019: 25 + 16 = 41
    (791_413, 33),            # Valencia 2019: 25 + 7 = 32 → 33
])
def test_concejales_loreg_179(poblacion: int, concejales: int) -> None:
    assert reparto_es.concejales_loreg_179(poblacion) == concejales


def test_votos_por_elector_municipal() -> None:
    assert reparto_es.votos_por_elector_municipal(80) == 2
    assert reparto_es.votos_por_elector_municipal(100) == 2
    assert reparto_es.votos_por_elector_municipal(101) == 4
    assert reparto_es.votos_por_elector_municipal(250) == 4
    assert reparto_es.votos_por_elector_municipal(251) is None


def test_magnitud_senado() -> None:
    assert reparto_es.magnitud_senado("42") == (4, 3)
    assert reparto_es.magnitud_senado("51") == (2, 2)
    assert reparto_es.magnitud_senado("07", "1") == (3, 2)     # Mallorca
    assert reparto_es.magnitud_senado("38", "7") == (1, 1)     # El Hierro
    total = (47 * 4 + 2 * 2
             + sum(e for e, _ in reparto_es.MAGNITUD_ISLAS_SENADO.values()))
    assert total == 208
    with pytest.raises(ValueError):
        reparto_es.magnitud_senado("42", "1")


def test_voto_limitado_los_mas_votados() -> None:
    r = reparto_es.voto_limitado({"a": 10, "b": 30, "c": 20, "d": 5}, 2)
    assert r.elegidos == {"b", "c"} and not r.empate


def test_voto_limitado_marca_el_empate_en_el_corte() -> None:
    r = reparto_es.voto_limitado({"a": 10, "b": 10, "c": 20}, 2)
    assert r.empate and "c" in r.elegidos and len(r.elegidos) == 2
    assert not reparto_es.voto_limitado({"a": 10, "b": 10, "c": 20}, 3).empate


def test_europeas_2019_dhondt_sin_barrera_da_los_54_oficiales() -> None:
    contenido = (FIX / "europeas_201905" / "08071905.DAT").read_bytes()
    nacional = [v for v in mir_es.parse_08(contenido) if v.ca == "99"]
    cands = mir_es.parse_03((FIX / "europeas_201905" / "03071905.DAT").read_bytes())
    validos = next(t for t in mir_es.parse_07((FIX / "europeas_201905" / "07071905.DAT")
                                              .read_bytes()) if t.ca == "99").validos
    reparto = reparto_es.dhondt({v.codigo: v.votos for v in nacional}, 54, validos, 0.0)
    oficial = {v.codigo: v.obtenidos for v in nacional}
    assert reparto == oficial
    por_sigla = {cands[c].sigla: e for c, e in reparto.items() if e}
    assert por_sigla == {"PSOE": 20, "PP": 12, "Cs": 7, "PODEMOS-IU": 6, "VOX": 3,
                         "AHORA REPÚBLICAS": 3, "JUNTS": 2, "CEUS": 1}
    # Con la barrera del Congreso (3 %) saldría otra cosa: la regla importa.
    assert reparto_es.dhondt({v.codigo: v.votos for v in nacional}, 54, validos, 0.03) != oficial
