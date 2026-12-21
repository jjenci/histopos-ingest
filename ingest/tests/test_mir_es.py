"""Parsers de los DAT del Ministerio para Senado, europeas y municipales (sin red ni BD).

Fixtures: recortes de los ficheros `_MUNI` de 2019 del mirror JaimeObregon/infoelectoral
en el commit fijado (`mir.JAIME_SHA`), con las líneas tal cual (latin-1, `\\n`):

- `senado_201911/`: Baleares (07), Soria (42) y Ceuta (51). 04, 07 y 08 completos para
  esas provincias. 05 y 06 solo de unos municipios (Ceuta, seis de Soria, dos por isla
  balear). Del 03, las candidaturas de esos candidatos y sus cabeceras.
- `europeas_201905/`: 07 y 08 con el total nacional y Soria. 05 y 06 de cinco
  municipios de Soria.
- `municipales_201905/`: la provincia de Soria completa (05, 06, 07, 08, 11, 12).

En el 04 y el 12, los nombres y apellidos de los candidatos se han sustituido por
`CANDIDATO` sin mover ninguna posición: los tests no los necesitan.
"""

from __future__ import annotations

import io
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest.sources import mir, mir_es

FIX = Path(__file__).parent / "fixtures" / "mir_es_2019_recorte"
SE = FIX / "senado_201911"
EU = FIX / "europeas_201905"
MU = FIX / "municipales_201905"


def _b(carpeta: Path, nombre: str) -> bytes:
    return (carpeta / nombre).read_bytes()


# ── Mirror y ZIP ─────────────────────────────────────────────────────────────


def test_url_mirror_por_tipo() -> None:
    assert mir.url_mirror("03", 2019, 11, "06") == (
        "https://raw.githubusercontent.com/JaimeObregon/infoelectoral/"
        f"{mir.JAIME_SHA}/files/senado/03201911_MUNI/06031911.DAT"
    )
    assert "/files/europeas/07201905_MUNI/08071905.DAT" in mir.url_mirror("07", 2019, 5, "08")
    assert "/files/municipales/04201905_MUNI/12041905.DAT" in mir.url_mirror("04", 2019, 5, "12")
    # El Congreso sigue en su mirror de siempre.
    assert mir.url_mirror("02", 2023, 7, "10") == mir.MIRROR_BASE.format(
        folder="02202307_MESA", file="10022307.DAT")
    with pytest.raises(ValueError):
        mir.url_mirror("05", 2019, 5, "06")


def test_el_sha_del_mirror_esta_fijado() -> None:
    assert len(mir.JAIME_SHA) == 40 and mir.JAIME_SHA in mir.MIRROR_JAIME


def test_leer_zip_ignora_lo_que_no_es_dat() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("FICHEROS.rtf", b"spec")
        zf.writestr("sub/02031911.DAT", _b(SE, "02031911.DAT"))
        zf.writestr("08031911.dat", b"x")
    assert sorted(mir.leer_zip(buf.getvalue())) == ["02031911.DAT", "08031911.DAT"]


# ── 02 y 03 ──────────────────────────────────────────────────────────────────


def test_02_fecha_de_celebracion() -> None:
    p = mir_es.parse_02(_b(SE, "02031911.DAT"))
    assert (p.tipo, p.anio, p.mes, p.fecha) == ("03", 2019, 11, date(2019, 11, 10))
    assert mir_es.parse_02(_b(EU, "02071905.DAT")).fecha == date(2019, 5, 26)
    assert mir_es.parse_02(_b(MU, "02041905.DAT")).fecha == date(2019, 5, 26)


def test_03_candidaturas_con_cabeceras() -> None:
    cands = mir_es.parse_03(_b(EU, "03071905.DAT"))
    psoe = cands["000003"]
    assert psoe.sigla == "PSOE" and psoe.cabecera_nacional == "000003"
    assert mir_es.parse_03(_b(EU, "03071905.DAT")) == mir.parse_candidaturas(EU / "03071905.DAT")


# ── Senado: 04 / 06 / 07 / 08 ───────────────────────────────────────────────


def test_04_senado_codigo_de_senador_y_elegido() -> None:
    cands = mir_es.parse_04_senado(_b(SE, "04031911.DAT"))
    # Soria: provincia 42, distrito 9 (la provincia entera), 4 elegidos.
    soria = [c for k, c in cands.items() if k.startswith("429")]
    assert sum(c.elegido for c in soria) == 4
    # Baleares: tres islas (071, 072, 073) y 3 + 1 + 1 elegidos.
    for isla, n in (("071", 3), ("072", 1), ("073", 1)):
        assert sum(c.elegido for k, c in cands.items() if k.startswith(isla)) == n
    assert all(len(c.candidatura) == 6 for c in cands.values())


def test_06_senado_codigo_de_senador_y_distrito_99() -> None:
    filas = list(mir_es.parse_06(_b(SE, "06031911.DAT")))
    assert {f.distrito for f in filas} == {"99"}
    cands = mir_es.parse_04_senado(_b(SE, "04031911.DAT"))
    # Todo código de senador del 06 cruza con un candidato del 04.
    assert {f.codigo for f in filas} <= set(cands)


def test_06_distrito_99_es_el_total_municipal() -> None:
    """Un municipio con distritos trae una línea por distrito y otra con 99 (total):
    quien suma tiene que quedarse con una de las dos cosas, no con ambas."""
    base = "07201905142079" + "{d}" + "000003" + "00001000" + "000"
    content = "\n".join(base.format(d=d) for d in ("01", "02", "99")).encode("latin-1")
    filas = list(mir_es.parse_06(content))
    assert [(f.municipio, f.distrito, f.votos) for f in filas] == [
        ("079", "01", 1000), ("079", "02", 1000), ("079", "99", 1000)]


def test_07_senado_circunscripciones_y_escanos() -> None:
    t = {(x.provincia, x.distrito): x for x in mir_es.parse_07(_b(SE, "07031911.DAT"))}
    assert t[("42", "9")].escanos == 4 and t[("42", "9")].nombre == "Soria"
    assert t[("51", "9")].escanos == 2
    assert [t[("07", d)].escanos for d in "1239"] == [3, 1, 1, 5]
    assert t[("07", "1")].nombre == "Mallorca"
    soria = t[("42", "9")]
    assert soria.votantes == soria.blancos + soria.nulos + soria.candidaturas
    assert soria.validos == soria.blancos + soria.candidaturas


def test_08_senado_obtenidos_suman_la_magnitud() -> None:
    filas = list(mir_es.parse_08(_b(SE, "08031911.DAT")))
    por_circ: Counter[tuple[str, str]] = Counter()
    for f in filas:
        por_circ[(f.provincia, f.distrito)] += f.obtenidos
    assert por_circ == {("07", "1"): 3, ("07", "2"): 1, ("07", "3"): 1,
                        ("42", "9"): 4, ("51", "9"): 2}


# ── Europeas ────────────────────────────────────────────────────────────────


def test_07_08_europeas_total_nacional() -> None:
    nac = [x for x in mir_es.parse_07(_b(EU, "07071905.DAT")) if x.ca == "99"]
    assert len(nac) == 1 and nac[0].escanos == 54
    votos = [v for v in mir_es.parse_08(_b(EU, "08071905.DAT")) if v.ca == "99"]
    assert sum(v.obtenidos for v in votos) == 54
    assert max(votos, key=lambda v: v.votos).codigo == "000003"   # PSOE


# ── Municipales: 05 / 11 / 12 ───────────────────────────────────────────────


def test_05_municipales_poblacion_y_magnitud() -> None:
    t = {x.municipio: x for x in mir_es.parse_05(_b(MU, "05041905.DAT"))}
    soria = t["173"]
    assert soria.nombre == "Soria" and soria.distrito == "99"
    assert soria.escanos == 21 and 20_000 < soria.poblacion <= 50_000
    assert len(t) == 29


def test_11_y_12_municipios_de_menos_de_250() -> None:
    t11 = list(mir_es.parse_11(_b(MU, "11041905.DAT")))
    assert len(t11) == 154
    assert {x.escanos for x in t11} <= {1, 3, 5}
    c12 = list(mir_es.parse_12(_b(MU, "12041905.DAT")))
    assert {(c.provincia) for c in c12} == {"42"}
    # Los votos y obtenidos de la candidatura se repiten en cada candidato de la lista.
    por_cand: dict[tuple[str, str], set[tuple[int, int]]] = {}
    for c in c12:
        por_cand.setdefault((c.municipio, c.candidatura), set()).add(
            (c.votos_candidatura, c.obtenidos_candidatura))
    assert all(len(v) == 1 for v in por_cand.values())
    # Y los obtenidos de la candidatura son sus candidatos con «S».
    elegidos: Counter[tuple[str, str]] = Counter()
    for c in c12:
        elegidos[(c.municipio, c.candidatura)] += c.elegido
    assert all(next(iter(v))[1] == elegidos[k] for k, v in por_cand.items())


def test_totales_a_la_forma_del_censo() -> None:
    t = next(iter(mir_es.parse_05(_b(MU, "05041905.DAT"))))
    tm = t.como_totales_mesa()
    assert (tm.censo, tm.votantes, tm.votos_validos) == (t.censo_ine, t.votantes, t.validos)
