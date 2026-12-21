"""Escaños y cuadre del Congreso desde los DAT del Ministerio (`congreso_es`), sin BD.

Fixtures (`fixtures/mir_congreso_recorte/`), de los ZIP `_MESA` del mirror
MiguelIbanezG/Prediccion-elecciones (idénticos byte a byte a los del mirror
JaimeObregon/infoelectoral), con las líneas tal cual (latin-1):

- `<aaaamm>/07…` y `08…` completos de 1996-03, 2015-12, 2019-04 y 2023-07; del 03,
  solo las candidaturas con algún electo y sus cabeceras.
- `mesas_201512/`: las dos mesas de Abla (04-001, distrito 01, sección 001, A y B):
  09 y 10 completos de esas mesas y el total municipal (distrito 99) del 06.
- `mesas_199603/`: la única mesa de Agullana (17-001), con el 09, el 10 y el 06.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import pytest

from datamaps_ingest import congreso_es as ce
from datamaps_ingest.load import _normalizar_sigla, _raiz_nacional
from datamaps_ingest.seats import ESCANOS_CONGRESO_POR_PROVINCIA
from datamaps_ingest.sources import mir

FIX = Path(__file__).parent / "fixtures" / "mir_congreso_recorte"


def _dat(clave: str, nn: str, carpeta: str | None = None) -> Path:
    return FIX / (carpeta or clave) / f"{nn}02{clave[2:4]}{clave[4:6]}.DAT"


def _circ(clave: str) -> ce.Circunscripciones:
    return ce.leer_circunscripciones(
        _dat(clave, "07").read_bytes(), _dat(clave, "08").read_bytes())


# ── Magnitudes (07) ──────────────────────────────────────────────────────────

# Magnitudes oficiales que el reparto fijo de hoy daba mal. 1996: RD 1/1996 de
# convocatoria; 2019-04: RD 129/2019. Están en el 07 de cada proceso.
MAGNITUDES = {
    "199603": {"28": 34, "08": 31, "33": 9, "41": 13, "46": 16, "15": 9, "42": 3,
               "48": 9, "03": 11, "29": 10, "06": 6, "51": 1, "52": 1},
    "201904": {"28": 37, "08": 32, "33": 7, "41": 12, "46": 15, "15": 8, "42": 2,
               "48": 8, "03": 12, "29": 11, "06": 6, "51": 1, "52": 1},
}


@pytest.mark.parametrize("clave", sorted(MAGNITUDES))
def test_magnitudes_por_eleccion(clave: str) -> None:
    mag = ce.magnitudes_por_eleccion(_dat(clave, "07").read_bytes())
    assert len(mag) == 52 and sum(mag.values()) == 350
    for prov, escanos in MAGNITUDES[clave].items():
        assert mag[prov] == escanos, prov


def test_la_tabla_vigente_es_la_de_2023() -> None:
    """`ESCANOS_CONGRESO_POR_PROVINCIA` (geo.provincia.escanos_congreso) es el reparto
    de 2023 (RD 400/2023): Valencia 16 y Badajoz 5, no los 15 y 6 de 2019."""
    assert ce.magnitudes_por_eleccion(_dat("202307", "07").read_bytes()) == \
        ESCANOS_CONGRESO_POR_PROVINCIA


# ── Escaños (08) y cuadre ────────────────────────────────────────────────────

# Diputados por partido (sigla canónica de `load._normalizar_sigla` sobre la raíz
# nacional de la candidatura, como los agrupa la carga). Resultados oficiales.
OFICIALES = {
    "199603": {"PP": 156, "PSOE": 141, "IU": 21, "CIU": 16, "EAJ-PNV": 5, "CC": 4,
               "BNG": 2, "HB": 2, "EA": 1, "ERC": 1, "UV": 1},
    "201512": {"PP": 123, "PSOE": 90, "PODEMOS": 42, "C'S": 40, "EN COMÚ": 12,
               "ERC-CATSI": 9, "PODEMOS-COM": 9, "DL": 8, "PODEMOS-EN": 6, "EAJ-PNV": 6,
               "IU-UPEC": 2, "EH-BILDU": 2, "CCA-PNC": 1},
    "201904": {"PSOE": 123, "PP": 66, "CS": 57, "PODEMOS-IU-": 33, "VOX": 24,
               "ERC-SOBIRAN": 15, "JUNTS": 7, "ECP-GUANYEM": 7, "EAJ-PNV": 6,
               "EH-BILDU": 4, "PODEMOS-EU-": 2, "NA+": 2, "CCA-PNC": 2,
               "COMPROMÍS 2": 1, "PRC": 1},
    "202307": {"PP": 137, "PSOE": 121, "VOX": 33, "SUMAR": 31, "ERC": 7, "JUNTS": 7,
               "EH-BILDU": 6, "EAJ-PNV": 5, "CCa": 1, "BNG": 1, "UPN": 1},
}


@pytest.mark.parametrize("clave", sorted(OFICIALES))
def test_escanos_del_08_cuadran_con_los_oficiales(clave: str) -> None:
    circ = _circ(clave)
    problemas, avisos = ce.comprobar_escanos(circ)
    assert problemas == [] and avisos == []   # D'Hondt sobre el 08 reproduce el 08
    candidaturas = mir.parse_candidaturas(_dat(clave, "03"))
    por_partido: dict[str, int] = defaultdict(int)
    for (_prov, cod), e in circ.escanos.items():
        por_partido[_normalizar_sigla(candidaturas[_raiz_nacional(cod, candidaturas)].sigla)] += e
    assert dict(por_partido) == OFICIALES[clave]
    assert sum(por_partido.values()) == 350


def test_madrid_1996_34_diputados() -> None:
    circ = _circ("199603")
    assert sum(e for (p, _c), e in circ.escanos.items() if p == "28") == 34
    assert sum(e for (p, _c), e in circ.escanos.items() if p == "33") == 9


def test_comprobar_escanos_detecta_magnitud_y_total() -> None:
    circ = _circ("199603")
    circ.magnitud["28"] = 37                     # el reparto de hoy
    problemas, _ = ce.comprobar_escanos(circ)
    assert any(p.startswith("provincia 28: 34 electos") for p in problemas)
    assert any(p.startswith("total: magnitudes 353") for p in problemas)


# ── Cuadre por mesa ──────────────────────────────────────────────────────────


def _mesas(clave: str, carpeta: str):
    tot = mir.totales_por_mesa(mir.parse_totales_mesa(_dat(clave, "09", carpeta)))
    vot = mir.aggregate_votos_mesa(mir.parse_votos_mesa(_dat(clave, "10", carpeta)))
    v06 = ce.votos_municipio_06(_dat(clave, "06", carpeta).read_bytes())
    return tot, vot, v06


def test_2015_el_09_se_queda_corto_y_manda_el_10() -> None:
    """Registro real: Abla, mesa 04-001-01-001-A. El 09 da 354 votos a candidaturas
    (2 blancos, 13 nulos); los 13 registros del 10 suman 355, como el 06."""
    tot, vot, v06 = _mesas("201512", "mesas_201512")
    a, b = "0400101001A", "0400101001B"
    assert tot[a].votos_validos - tot[a].votos_blancos == 354
    assert sum(v for (mc, _c), v in vot.items() if mc == a) == 355
    assert ce.mesas_descuadradas(tot, vot) == {a: 1}
    # El 06 de Abla coincide con Σ10 de sus dos mesas: no falta ningún registro.
    suma10 = defaultdict(int)
    for (_mc, c), v in vot.items():
        suma10[c] += v
    assert {c: v for (_p, _m, c), v in v06.items() if v} == {c: v for c, v in suma10.items() if v}

    con = ce.conciliar_mesas(tot, vot, v06)
    assert con.recontadas == {a: 1} and con.completadas == {} and con.sin_resolver == []
    t = con.totales_mesa[a]
    assert (t.votos_validos, t.votos_blancos, t.votos_nulos, t.votantes) == (357, 2, 13, 370)
    assert con.totales_mesa[b] == tot[b]
    assert ce.mesas_descuadradas(con.totales_mesa, con.votos_mesa) == {}


def test_1996_faltan_en_el_10_las_candidaturas_autonomicas() -> None:
    """Registro real: Agullana (17-001), mesa única. El 09 da 439 votos a candidaturas;
    el 10 no trae CiU (000015) ni ERC (000025): suma 164. El 06 los tiene (234 y 41)."""
    tot, vot, v06 = _mesas("199603", "mesas_199603")
    m = "1700101001U"
    assert tot[m].votos_validos - tot[m].votos_blancos == 439
    assert (m, "000015") not in vot and (m, "000025") not in vot
    assert ce.mesas_descuadradas(tot, vot) == {m: -275}

    con = ce.conciliar_mesas(tot, vot, v06)
    assert con.completadas == {m: 275} and con.recontadas == {} and con.sin_resolver == []
    assert con.votos_mesa[(m, "000015")] == 234 and con.votos_mesa[(m, "000025")] == 41
    assert con.totales_mesa[m] == tot[m]          # el 09 era el bueno
    assert ce.mesas_descuadradas(con.totales_mesa, con.votos_mesa) == {}


def test_hueco_no_atribuible_queda_sin_resolver() -> None:
    """Si el hueco del 06 no es exactamente el de la mesa, no se inventa nada."""
    tot, vot, v06 = _mesas("199603", "mesas_199603")
    m = "1700101001U"
    tot[m] = replace(tot[m], votos_validos=tot[m].votos_validos + 5)
    con = ce.conciliar_mesas(tot, vot, v06)
    assert con.sin_resolver == ["17001"] and con.completadas == {} and con.recontadas == {}
    assert ce.mesas_descuadradas(con.totales_mesa, con.votos_mesa) == {m: -280}


def test_comprobar_carga_falla_con_mesas_descuadradas() -> None:
    tot, vot, _ = _mesas("199603", "mesas_199603")
    problemas, _ = ce.comprobar_carga(_circ("199603"), tot, vot)
    assert any("1 mesas con Σ candidaturas" in p for p in problemas)
