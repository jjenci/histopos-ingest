"""Tests de la logica pura de gobiernos (`datamaps_ingest.gobiernos`), sin red ni BD.

Las fixtures de `fixtures/gobiernos/` son respuestas REALES de WDQS grabadas el 2026-10-25 con
`scripts/medir_gobiernos.py --grabar`, con las mismas plantillas que el cargador: P6/P35 de
España y de Cataluña, titulares (P39) de los cargos de Cataluña, Extremadura, California y
Virginia Occidental (recortados a los que acaban desde 1900, mas los tres mas antiguos de
cada cargo), P102 de esas personas y nombre, sigla, color, posicion e ideologia de sus
partidos. Si Wikidata cambia, estos tests siguen describiendo lo que se midio.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from datamaps_ingest import gobiernos as gb
from datamaps_ingest import relaciones_hist as rh

D = dt.date
FIX = Path(__file__).parent / "fixtures" / "gobiernos"
MIGRACIONES = Path(__file__).resolve().parents[2] / "db" / "migrations"

ESPANA, CATALUNA_U, CARGO_CAT, CARGO_EXT, CARGO_WV = (
    "Q29", "Q5705", "Q16933549", "Q3049413", "Q20801652")
UCD, PSOE, AP, PP, CDC, PSC = ("Q549209", "Q138198", "Q2838243", "Q185088", "Q1129443",
                               "Q2055003")
DEM, REP = "Q29552", "Q29468"
CALVO_SOTELO, GONZALEZ, AZNAR, ZAPATERO, RAJOY, SANCHEZ = (
    "Q273129", "Q156799", "Q55637", "Q41395", "Q10819", "Q6070218")
PUJOL, ILLA, TARRADELLAS, JUSTICE = "Q458702", "Q64577417", "Q8005", "Q20684288"


def _fx(nombre: str) -> list[dict]:
    return rh.aplana(json.loads((FIX / f"{nombre}.json").read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def afs() -> dict[str, list[gb.Afiliacion]]:
    return gb.afiliaciones(_fx("p102"))


@pytest.fixture(scope="module")
def nacionales() -> list[gb.Mandato]:
    return [m for m in gb.mandatos(_fx("mandato"), None, None, "P6") if m.unidad == ESPANA]


def _unidad_cataluna() -> gb.Unidad:
    return next(u for u in gb.lee_unidades() if u.unidad == "ine_ccaa:09")


@pytest.fixture(scope="module")
def cataluna() -> tuple[list[gb.Mandato], int, Counter]:
    u = _unidad_cataluna()
    c: Counter = Counter()
    m39 = gb.mandatos([f for f in _fx("p39_cargos") if f["c"] in u.cargos], u.rol, u.desde,
                      "P39", c)
    m6 = gb.mandatos([f for f in _fx("mandato") if f["u"] == u.qid and f["rol"] == u.rol],
                     u.rol, u.desde, "P6", c)
    ms, dup = gb.deduplica(m39, m6)
    return ms, dup, c


# ── Posiciones ───────────────────────────────────────────────────────────────────


def test_posiciones_de_wikidata():
    assert gb.posicion_de("Q844072") == "centroderecha"
    assert gb.posicion_de("Q76074") == "derecha"
    assert gb.posicion_de("Q1030814") == "transversal"
    assert gb.posicion_de("Q737014") == "centroizquierda"
    assert gb.posicion_de("Q7272") is None  # socialismo: una ideologia, no una posicion


def test_un_valor_que_no_es_posicion_no_se_traduce_y_se_cuenta():
    malas = [{"o": "Q1", "v": "Q7272", "st": "Q1-x"}]
    buenas, no = gb.posiciones(_fx("posicion") + malas)
    assert no == Counter({"Q7272": 1})
    assert all(p.posicion for p in buenas)
    psoe = [p.posicion for p in buenas if p.partido == PSOE]
    pp = [p.posicion for p in buenas if p.partido == PP]
    assert psoe == ["centroizquierda"]
    # Wikidata dice «derecha» del PP, no «centroderecha»: el texto del «hecho cuando» no sale de
    # aqui (decision del usuario en la PR).
    assert pp == ["derecha"]


def test_etiquetas_medidas_casan_con_las_claves():
    """Las etiquetas grabadas de WDQS dicen lo que la clave promete (no fijadas de memoria)."""
    eti = {f["v"]: (f.get("en") or "").lower() for f in _fx("etiquetas_posicion")}
    esperado = {"extrema_izquierda": ("far-left politics", "radical left"),
                "izquierda": ("left-wing",), "centroizquierda": ("centre-left",),
                "centro": ("centrism",),
                "centroderecha": ("centre-right",), "derecha": ("right-wing",),
                "extrema_derecha": ("right-wing extremism", "far-right", "alt-right"),
                "transversal": ("big tent", "syncretic politics")}
    for clave, (_, _, qids) in gb.POSICIONES.items():
        for q in qids:
            assert eti[q] in esperado[clave], (clave, q, eti[q])


def test_la_151_siembra_las_mismas_posiciones():
    sql = (MIGRACIONES / "151_hist_partidos.up.sql").read_text(encoding="utf-8")
    bloque = sql.split("INSERT INTO hist.posicion_politica")[1].split(";", 1)[0]
    filas = re.findall(r"\('([a-z_]+)',\s*'[^']*',\s*(-?\d+|NULL),\s*'\{([^}]*)\}'", bloque)
    sembradas = {k: (None if e == "NULL" else int(e), tuple(q.split(","))) for k, e, q in filas}
    assert sembradas == {k: (eje, qids) for k, (_, eje, qids) in gb.POSICIONES.items()}


def test_bloque_de_eje():
    assert [gb.bloque_de_eje(e) for e in (-3, -1, 0, 1, None)] == [
        "izquierda", "izquierda", "centro", "derecha", None]


# ── Partidos ─────────────────────────────────────────────────────────────────────


def test_info_de_partidos():
    ip = gb.info_partidos(_fx("partidos"))
    assert (ip[PSOE].sigla, ip[PSOE].color_hex) == ("PSOE", "#EF1C27")
    # «populares» es el P1813 en español del PP: gana la sigla de verdad.
    assert (ip[PP].sigla, ip[PP].color_hex, ip[PP].nombre) == ("PP", "#1D84CE", "Partido Popular")
    assert ip[PP].puntos[0] == D(1989, 1, 20)
    assert ip[UCD].puntos[2] == D(1983, 2, 18)
    assert ip[REP].sigla == "GOP"


# ── Afiliaciones y partido en una fecha ──────────────────────────────────────────


def test_aznar_ap_y_despues_pp(afs):
    por_partido = {a.partido: a.puntos for a in afs[AZNAR]}
    assert por_partido[AP][0] == D(1979, 1, 1) and por_partido[AP][2] == D(1989, 1, 1)
    assert por_partido[PP][0] == D(1989, 1, 1) and por_partido[PP][2] is None
    assert gb.partido_en(afs[AZNAR], D(1985, 7, 1)) == (AP, "fechado")
    assert gb.partido_en(afs[AZNAR], D(1996, 7, 1)) == (PP, "fechado")


def test_rajoy_lo_fechado_gana_a_lo_que_no(afs):
    """Rajoy trae PP desde 1989 y otros tres P102, uno sin fecha (el grupo parlamentario)."""
    assert len(afs[RAJOY]) == 4
    assert any(not a.fechada for a in afs[RAJOY])
    assert gb.partido_en(afs[RAJOY], D(2012, 7, 1)) == (PP, "fechado")


def test_illa_unico_p102_sin_fecha(afs):
    assert [(a.partido, a.fechada) for a in afs[ILLA]] == [(PSC, False)]
    assert gb.partido_en(afs[ILLA], D(2025, 7, 1)) == (PSC, "unico_sin_fecha")


def test_dos_sin_fecha_es_ambiguo():
    afs = [gb.Afiliacion("Q1", "Q10", None, "wd:a"), gb.Afiliacion("Q1", "Q11", None, "wd:b")]
    assert gb.partido_en(afs, D(2000, 1, 1)) == (None, "ambiguo")
    assert gb.partido_en([], D(2000, 1, 1)) == (None, "sin_afiliacion")


def test_el_calificador_del_mandato_gana_y_lo_editorial_mas(afs):
    calif = gb.Afiliacion(RAJOY, "Q99", (D(2011, 12, 21), D(2011, 12, 21), None, None, "day"),
                          "wd:m|pq:P102|Q99", "calificador", mandato="wd:m")
    assert gb.partido_en(afs[RAJOY] + [calif], D(2012, 7, 1)) == ("Q99", "calificador")
    # El calificador de OTRO mandato no cuenta.
    assert gb.partido_en(afs[RAJOY] + [calif], D(2012, 7, 1), mandato="wd:otro") == (
        PP, "fechado")
    edit = gb.Afiliacion(RAJOY, "Q98", (D(2010, 1, 1), D(2010, 1, 1), None, None, "day"),
                         "csv:x", "editorial")
    assert gb.partido_en(afs[RAJOY] + [calif, edit], D(2012, 7, 1)) == ("Q98", "editorial")


def test_gobernador_que_cambia_de_partido(afs):
    """Jim Justice gana en 2016 como democrata y pasa al Partido Republicano en agosto de 2017:
    su P102 esta fechado y el partido cambia a mitad de mandato."""
    assert gb.partido_en(afs[JUSTICE], D(2017, 7, 1)) == (DEM, "fechado")
    assert gb.partido_en(afs[JUSTICE], D(2018, 7, 1)) == (REP, "fechado")


# ── Mandatos ─────────────────────────────────────────────────────────────────────


def test_recorte_de_cataluna(cataluna):
    """El cargo trae presidentes desde 1359: con `desde` 1977-09-29 los medievales caen y
    Tarradellas (presidente en el exilio desde 1954) se recorta al restablecimiento."""
    ms, _, c = cataluna
    assert c["P39_antes_de_desde"] >= 3
    assert all(m.puntos[3] is None or m.puntos[3] > D(1977, 9, 29) for m in ms)
    tarra = next(m for m in ms if m.persona == TARRADELLAS)
    assert tarra.puntos[0] == D(1977, 9, 29) and tarra.attrs.get("recortada")
    assert [m.persona for m in ms][:2] == [TARRADELLAS, PUJOL]


def test_p6_que_repite_un_p39_sobra_pero_deja_su_partido(cataluna):
    """Illa sale por P39 y por el P6 de Cataluña (este con pq:P102 PSC): queda uno, el P39, con
    el partido del P6."""
    ms, dup, _ = cataluna
    illa = [m for m in ms if m.persona == ILLA]
    assert dup == 1 and len(illa) == 1
    assert illa[0].attrs["prop"] == "P39" and illa[0].partido == PSC
    assert illa[0].attrs["partido_de"].startswith("wd:")


def test_p6_sin_p39_se_queda():
    p39 = [gb.Mandato("C", "Q1", None, "head_of_government",
                      (D(2000, 1, 1), D(2000, 1, 1), None, None, "day"), "wd:a")]
    p6 = [gb.Mandato("U", "Q1", None, "head_of_government",
                     (D(2000, 1, 20), D(2000, 1, 20), None, None, "day"), "wd:b"),
          gb.Mandato("U", "Q2", None, "head_of_government",
                     (D(2010, 1, 1), D(2010, 1, 1), None, None, "day"), "wd:c")]
    ms, dup = gb.deduplica(p39, p6)
    assert dup == 1 and [m.src_ref for m in ms] == ["wd:a", "wd:c"]


def test_mandato_sin_fecha_se_descarta():
    c: Counter = Counter()
    filas = [{"c": "Q1", "e": "Q2", "st": "Q2-a"}]
    assert gb.mandatos(filas, "head_of_government", None, "P39", c) == []
    assert c["P39_sin_fecha"] == 1


def test_extremadura_rodriguez_ibarra(afs):
    u = next(u for u in gb.lee_unidades() if u.unidad == "ine_ccaa:11")
    ms = gb.mandatos([f for f in _fx("p39_cargos") if f["c"] in u.cargos], u.rol, u.desde, "P39")
    m = gb.vigente(ms, D(1990, 7, 1))
    assert m.persona == "Q2512061" and m.puntos[0] == D(1982, 12, 20)
    assert gb.partido_en(afs[m.persona], D(1990, 7, 1)) == (PSOE, "unico_sin_fecha")


def test_dos_pasadas_dan_los_mismos_src_ref(cataluna):
    """La identidad de cada fila sale del enunciado, no del orden: recalcular da lo mismo."""
    ms, _, _ = cataluna
    otra = gb.deduplica(*[gb.mandatos(
        [f for f in reversed(_fx(n)) if f.get("c") in _unidad_cataluna().cargos
         or f.get("u") == CATALUNA_U and f.get("rol") == "head_of_government"],
        "head_of_government", _unidad_cataluna().desde, p) for n, p in (("p39_cargos", "P39"),
                                                                        ("mandato", "P6"))])[0]
    assert [m.src_ref for m in ms] == [m.src_ref for m in otra]
    a = gb.afiliaciones(_fx("p102"))
    b = gb.afiliaciones(list(reversed(_fx("p102"))))
    assert {k: [x.src_ref for x in v] for k, v in a.items()} == {
        k: [x.src_ref for x in v] for k, v in b.items()}


# ── Los casos del «hecho cuando» ─────────────────────────────────────────────────

#: España, 1 de julio de cada año: (desde, hasta, presidente, partido). La misma tabla que
#: comprueba `scripts/verify_gobiernos.sql` sobre `hist.gobierno_en`.
ESPANA_1982_2025 = (
    (1982, 1982, CALVO_SOTELO, UCD), (1983, 1995, GONZALEZ, PSOE), (1996, 2003, AZNAR, PP),
    (2004, 2011, ZAPATERO, PSOE), (2012, 2017, RAJOY, PP), (2018, 2025, SANCHEZ, PSOE),
)


def test_espana_1982_2025(nacionales, afs):
    esperado = {a: (p, q) for d, h, p, q in ESPANA_1982_2025 for a in range(d, h + 1)}
    obtenido = {}
    for año in range(1982, 2026):
        m = gb.vigente(nacionales, D(año, 7, 1))
        obtenido[año] = (m.persona, gb.partido_en(afs[m.persona], D(año, 7, 1), m.src_ref)[0])
    assert obtenido == esperado


def test_cataluna_2000_pujol_cdc(cataluna, afs):
    ms, _, _ = cataluna
    m = gb.vigente(ms, D(2000, 7, 1))
    assert m.persona == PUJOL
    assert gb.partido_en(afs[PUJOL], D(2000, 7, 1)) == (CDC, "fechado")


def test_cataluna_sin_presidente_en_el_155(cataluna):
    ms, _, _ = cataluna
    assert gb.vigente(ms, D(2018, 1, 1)) is None


# ── Catalogos ────────────────────────────────────────────────────────────────────


def test_los_catalogos_del_repo_cargan():
    unidades = gb.lee_unidades()
    assert len([u for u in unidades if u.unidad.startswith("ine_ccaa:")]) == 19
    assert len([u for u in unidades if u.unidad.startswith("adm1:US-")]) >= 51
    gb.lee_gobiernos()
    casados = {c.qid: c.sigla for c in gb.lee_partidos()}
    assert casados[PSOE] == "PSOE" and casados[PP] == "PP" and casados[CDC] == "CDC"


def test_los_cargos_del_catalogo_son_los_medidos():
    """Cada CCAA del catalogo lleva el P1313 que se midio, salvo las tres que no lo tienen."""
    p1313 = {}
    for f in _fx("unidades"):
        p1313.setdefault(f["iso"], set()).update([f["c"]] if f.get("c") else [])
    ine_a_iso = {v: k for k, v in gb.ISO_A_INE_CCAA.items()}
    for u in gb.lee_unidades():
        if not u.unidad.startswith("ine_ccaa:"):
            continue
        medidos = p1313[ine_a_iso[u.unidad.split(":")[1]]]
        assert set(u.cargos) == medidos or (not medidos and "P1001" in u.nota), u


def _csv(tmp_path: Path, cabecera: tuple[str, ...], *filas: str) -> Path:
    p = tmp_path / "x.csv"
    p.write_text("# comentario\n" + ",".join(cabecera) + "\n" + "\n".join(filas) + "\n",
                 encoding="utf-8")
    return p


FILA_OK = ("mandato,Q8005,Josep Tarradellas,ine_ccaa:09,,head_of_government,"
           "1977-10-23,1977-10-23,1980-05-08,1980-05-08,day,probable,Fuente citada")


def test_catalogo_editorial_valido(tmp_path):
    filas = gb.lee_gobiernos(_csv(tmp_path, gb.COLUMNAS_GOBIERNOS, FILA_OK))
    assert filas[0].clave == "csv:mandato|Q8005|ine_ccaa:09|head_of_government|1977-10-23"


@pytest.mark.parametrize("mala", [
    FILA_OK.replace("mandato,", "gobierno,"),                       # tipo
    FILA_OK.replace("Q8005", "8005"),                                 # QID
    FILA_OK.replace("ine_ccaa:09", "Cataluña"),                       # unidad
    FILA_OK.replace("head_of_government", "rey"),                     # rol
    FILA_OK.replace("probable", "segura"),                            # confianza
    FILA_OK.replace(",day,", ",dia,"),                                # precision
    FILA_OK.replace("Fuente citada", ""),                             # nota
    FILA_OK.replace("1980-05-08,1980-05-08", "1970-05-08,1970-05-08"),  # desordenadas
    "posicion,Q185088,PP,centro_derecha,,,1989-01-01,,,,year,probable,x",  # clave
    "afiliacion,Q1,,Q2,,head_of_government,2000-01-01,,,,year,probable,x",  # rol de mas
    "afiliacion,Q1,,Q2,,,,,,,unknown,probable,x",                     # sin fechas
])
def test_catalogo_editorial_invalido(tmp_path, mala):
    with pytest.raises(ValueError):
        gb.lee_gobiernos(_csv(tmp_path, gb.COLUMNAS_GOBIERNOS, mala))


def test_catalogo_editorial_duplicado(tmp_path):
    with pytest.raises(ValueError, match="duplicadas"):
        gb.lee_gobiernos(_csv(tmp_path, gb.COLUMNAS_GOBIERNOS, FILA_OK, FILA_OK))


def test_columnas_equivocadas(tmp_path):
    with pytest.raises(ValueError, match="columnas"):
        gb.lee_gobiernos(_csv(tmp_path, gb.COLUMNAS_PARTIDOS, "Q1,PP,,x"))


@pytest.mark.parametrize("filas", [
    ("Q1,PP,,x", "Q1,PSOE,,y"),     # QID repetido
    ("Q1,PP,,x", "Q2,PP,,y"),       # sigla repetida
    ("1,PP,,x",),                   # QID
    ("Q1,PP,,",),                   # nota
])
def test_casamientos_invalidos(tmp_path, filas):
    with pytest.raises(ValueError):
        gb.lee_partidos(_csv(tmp_path, gb.COLUMNAS_PARTIDOS, *filas))


@pytest.mark.parametrize("fila", [
    "ccaa09,Q5705,Q16933549,head_of_government,,x",
    "ine_ccaa:09,Q5705,,head_of_government,,x",
    "ine_ccaa:09,Q5705,Q16933549,presidente,,x",
    "ine_ccaa:09,Q5705,Q16933549,head_of_government,1977-13-01,x",
    "ine_ccaa:09,Q5705,Q16933549,head_of_government,,",
])
def test_unidades_invalidas(tmp_path, fila):
    with pytest.raises(ValueError):
        gb.lee_unidades(_csv(tmp_path, gb.COLUMNAS_UNIDADES, fila))


# ── Plantillas ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("nombre", ["SPARQL_P102", "SPARQL_PARTIDO", "SPARQL_POSICION",
                                    "SPARQL_IDEOLOGIA", "SPARQL_CARGO", "SPARQL_MANDATO"])
def test_plantillas_se_formatean(nombre):
    q = getattr(gb, nombre).format(valores="wd:Q29")
    assert "VALUES" in q and "wd:Q29" in q and "{{" not in q
    assert q.count("{") == q.count("}")
