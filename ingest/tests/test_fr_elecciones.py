"""Tests del adaptador de legislativas francesas (sin BD, sin red).

Los dos fixtures son recortes byte a byte de ficheros REALES del ministerio: se
han filtrado filas, no editado celdas, así que conservan sus trampas de formato.

  · `fr_legislatives_2024_t1_recorte.csv` — primera vuelta de 2024, 5 circos:
    Bouches-du-Rhône 4ª (`1304`, 12 candidatos, electo en primera vuelta, un
    candidato con 0 votos), Isère 3ª (`3803`, 12 candidatos), Corse-du-Sud 1ª
    (`2A01`, cuatro candidatos REG), Guadeloupe 1ª (`97101`) y la 1ª de los
    franceses del extranjero (`ZZ01`). Está en **cp850**: sin esa codificación
    «1ère» sale «1\\x8are».

  · `fr_legislatives_2022_t2_recorte.txt` — segunda vuelta de 2022, las MISMAS
    cinco circos, pero escritas a la manera de 2022 (`13`+`04`, `ZA`+`01`) y en
    cp1252 con `;` y bloques de candidato sin numerar. Guadeloupe trae dos
    candidatos DVG, que deben sumar.

Lo que se prueba son las trampas que fallan en silencio: la codificación, que el
código de una circo sea el mismo en 2022 y en 2024, que el despivotado sume por
nuance y que el escaño caiga en la vuelta en que se gana (y sea 0, no None, en
las demás filas, para que la suma de 577 sea exacta).
"""

from __future__ import annotations

import dataclasses
import io
import json
from pathlib import Path

import pytest

from datamaps_ingest.sources import fr_elecciones as fr
from datamaps_ingest.sources.elecciones_base import Descarga, validar

FIXTURES = Path(__file__).parent / "fixtures"
CSV_2024_T1 = FIXTURES / "fr_legislatives_2024_t1_recorte.csv"
TXT_2022_T2 = FIXTURES / "fr_legislatives_2022_t2_recorte.txt"

STATIC = "https://static.data.gouv.fr/resources"
URL_2024_T1 = (
    f"{STATIC}/resultats-du-1er-tour-des-elections-legislatives-2024-par-circonscription/"
    "20240701-162301/lg2024-resultats-circonscriptions-une-ligne-par-circo2.csv"
)
URL_2024_T2 = (
    f"{STATIC}/elections-legislatives-des-30-juin-et-7-juillet-2024-resultats-definitifs-du-2nd-tour/"
    "20240710-170728/resultats-definitifs-par-circonscription.csv"
)
URL_2022_T1 = (
    f"{STATIC}/elections-legislatives-des-12-et-19-juin-2022-resultats-definitifs-du-premier-tour/"
    "20220614-192511/resultats-par-niveau-cirlg-t1-france-entiere.txt"
)
URL_2022_T2 = (
    f"{STATIC}/elections-legislatives-des-12-et-19-juin-2022-resultats-definitifs-du-second-tour/"
    "20220621-175613/resultats-par-niveau-cirlg-t2-france-entiere.txt"
)
URL_2017_T1 = (
    f"{STATIC}/elections-legislatives-des-11-et-18-juin-2017-resultats-du-1er-tour/"
    "20170613-095447/Leg_2017_Resultats_T1_c.xlsx"
)
URL_2017_T2 = (
    f"{STATIC}/elections-legislatives-des-11-et-18-juin-2017-resultats-du-2nd-tour/"
    "20170620-101625/Leg_2017_Resultats_T2_c.xlsx"
)

CIRCOS_FIXTURE = {"1304", "3803", "2A01", "97101", "ZZ01"}


def _descarga(url: str, content: bytes, ext: str) -> Descarga:
    return Descarga(url=url, content=content, content_type=fr.CONTENT_TYPES[ext], extension=ext)


def _parse_2024_t1():
    return fr.parse([_descarga(URL_2024_T1, CSV_2024_T1.read_bytes(), "csv")], 2024)


def _parse_2022_t2():
    return fr.parse([_descarga(URL_2022_T2, TXT_2022_T2.read_bytes(), "txt")], 2022)


def _fila(parseado, circ: str, sigla: str):
    (f,) = [f for f in parseado.filas if f.circ_codigo == circ and f.sigla == sigla]
    return f


# ── Metadatos ────────────────────────────────────────────────────────────────

def test_elecciones_tres_a_doble_vuelta():
    els = fr.elecciones()
    assert sorted(els) == [2017, 2022, 2024]
    assert all(m.vueltas == 2 for m in els.values())
    assert all(m.escanos_totales == 577 for m in els.values())
    assert all(m.n_circunscripciones == 577 and m.escanos_tier1 == 577 for m in els.values())
    # Mismo découpage las tres veces: misma entidad por circo.
    assert {m.esquema_circ for m in els.values()} == {"fr_circo_2012"}
    assert els[2024].slug == "fr-legislativas-2024-06-30"
    assert els[2024].fecha.isoformat() == "2024-06-30"
    assert els[2024].jurisdiccion_id == fr.JURISDICCION == "FR-AN"


@pytest.mark.parametrize(
    ("url", "vuelta"),
    [(URL_2024_T1, 1), (URL_2024_T2, 2), (URL_2022_T1, 1), (URL_2022_T2, 2),
     (URL_2017_T1, 1), (URL_2017_T2, 2)],
)
def test_vuelta_de_url(url, vuelta):
    assert fr.vuelta_de_url(url) == vuelta


# ── Códigos ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("dept", "num", "esperado"),
    [
        (1, 1, "0101"),            # xlsx 2017: enteros
        ("01", "01", "0101"),      # 2022
        ("2A", 1, "2A01"),
        ("ZA", "01", "97101"),     # 2017/2022/GeoJSON: letras
        ("971", "01", "97101"),    # 2024: INSEE
        ("ZD", 7, "97407"),
        ("ZN", "02", "98802"),
        ("ZX", "01", "ZX01"),      # sin equivalente INSEE único: se conserva
        ("ZZ", 11, "ZZ11"),
    ],
)
def test_codigo_circo_normaliza_a_la_forma_de_2024(dept, num, esperado):
    assert fr.codigo_circo(dept, num) == esperado


def test_codigo_circo_rechaza_basura():
    with pytest.raises(ValueError):
        fr.codigo_circo("Code du département", "Code de la circonscription")


@pytest.mark.parametrize("marca", ["OUI", "élu", "Elu", "ELU", " oui "])
def test_es_elegido(marca):
    assert fr.es_elegido(marca)


@pytest.mark.parametrize("marca", ["NON", "QUALIF T2", "", None, "non élu"])
def test_no_es_elegido(marca):
    assert not fr.es_elegido(marca)


# ── 2024 primera vuelta (CSV ancho numerado, cp850) ──────────────────────────

def test_2024_t1_despivota_una_fila_por_circo_y_nuance():
    p = _parse_2024_t1()
    assert {c.codigo for c in p.circunscripciones} == CIRCOS_FIXTURE
    assert all(c.tier == 1 and c.escanos == 1 and c.codigo_padre is None
               for c in p.circunscripciones)
    claves = [(f.circ_codigo, f.sigla) for f in p.filas]
    assert len(claves) == len(set(claves))
    assert all(f.vuelta == 1 and f.tier == 1 for f in p.filas)
    # 1304 tiene 12 candidatos pero ECO y EXG están repetidos: 10 nuances.
    assert len([f for f in p.filas if f.circ_codigo == "1304"]) == 10


def test_2024_t1_suma_votos_de_candidatos_con_la_misma_nuance():
    p = _parse_2024_t1()
    # Corse-du-Sud 1ª: cuatro candidatos REG (8.456 + 594 + 213 + 151).
    assert _fila(p, "2A01", "REG").votos == 9414
    assert _fila(p, "1304", "ECO").votos == 927
    # Un candidato retirado con 0 votos sigue siendo una fila, con 0.
    assert _fila(p, "1304", "DVG").votos == 0


def test_2024_t1_escano_en_la_vuelta_en_que_se_gana():
    p = _parse_2024_t1()
    assert _fila(p, "1304", "UG").escanos == 1          # Elu = OUI
    assert _fila(p, "1304", "RN").escanos == 0          # QUALIF T2
    assert all(f.escanos == 0 for f in p.filas if (f.circ_codigo, f.sigla) != ("1304", "UG"))
    assert sum(f.escanos for f in p.filas) == 1


def test_2024_t1_descodifica_cp850_y_nombra_con_el_departamento():
    p = _parse_2024_t1()
    nombres = {c.codigo: c.nombre for c in p.circunscripciones}
    assert nombres["2A01"] == "Corse-du-Sud – 1ère circonscription"
    assert nombres["1304"] == "Bouches-du-Rhône – 4ème circonscription"
    assert nombres["97101"] == "Guadeloupe – 1ère circonscription"
    assert nombres["ZZ01"].startswith("Français établis hors de France – ")


def test_2024_t1_partidos_con_nombre_de_la_fuente():
    p = _parse_2024_t1()
    partidos = {x.sigla: x.nombre for x in p.partidos}
    assert partidos["UG"] == "Union de la gauche"
    assert partidos["RN"] == "Rassemblement National"
    assert {f.sigla for f in p.filas} <= set(partidos)


# ── 2022 segunda vuelta (txt `;` cp1252, bloques sin numerar) ────────────────

def test_2022_t2_mismos_codigos_que_2024():
    p22 = _parse_2022_t2()
    p24 = _parse_2024_t1()
    assert {c.codigo for c in p22.circunscripciones} == {c.codigo for c in p24.circunscripciones}
    assert {c.codigo: c.nombre for c in p22.circunscripciones} == {
        c.codigo: c.nombre for c in p24.circunscripciones if c.codigo != "ZZ01"
    } | {"ZZ01": "Français établis hors de France – 1ère circonscription"}


def test_2022_t2_bloques_posicionales_y_suma_por_nuance():
    p = _parse_2022_t2()
    assert all(f.vuelta == 2 for f in p.filas)
    # Guadeloupe 1ª: SERVA (15.624) y BIRAS (5.478), ambos DVG, uno electo.
    assert _fila(p, "97101", "DVG").votos == 21102
    assert _fila(p, "97101", "DVG").escanos == 1
    assert _fila(p, "2A01", "ENS") == dataclasses.replace(
        _fila(p, "2A01", "ENS"), votos=12013, escanos=1
    )
    assert _fila(p, "2A01", "REG").escanos == 0
    assert sum(f.escanos for f in p.filas) == 5
    assert all(f.escanos is not None for f in p.filas)
    partidos = {x.sigla: x.nombre for x in p.partidos}
    assert partidos["NUP"] == fr.NUANCES["NUP"]


def test_validar_pasa_con_meta_a_escala_del_fixture():
    meta24 = dataclasses.replace(fr.elecciones()[2024], n_circunscripciones=5, escanos_tier1=1)
    conteos = validar(meta24, _parse_2024_t1())
    assert conteos["circunscripciones_tier1"] == 5 and conteos["escanos_tier1"] == 1
    meta22 = dataclasses.replace(fr.elecciones()[2022], n_circunscripciones=5, escanos_tier1=5)
    conteos = validar(meta22, _parse_2022_t2())
    assert conteos["escanos"] == 5


def test_parse_rechaza_dos_ficheros_de_la_misma_vuelta():
    d = _descarga(URL_2022_T2, TXT_2022_T2.read_bytes(), "txt")
    with pytest.raises(ValueError, match="vuelta 2"):
        fr.parse([d, d], 2022)


# ── 2017 (xlsx) ──────────────────────────────────────────────────────────────

def test_2017_xlsx_cabecera_en_la_tercera_fila_y_departamentos_enteros():
    openpyxl = pytest.importorskip("openpyxl")
    fijas = [
        "Code du département", "Libellé du département", "Code de la circonscription",
        "Libellé de la circonscription", "Inscrits", "Abstentions", "% Abs/Ins", "Votants",
        "% Vot/Ins", "Blancs", "% Blancs/Ins", "% Blancs/Vot", "Nuls", "% Nuls/Ins",
        "% Nuls/Vot", "Exprimés", "% Exp/Ins", "% Exp/Vot",
    ]
    bloque = ["N°Panneau", "Sexe", "Nom", "Prénom", "Nuance", "Voix", "% Voix/Ins",
              "% Voix/Exp", "Sièges"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Circo. leg. T2"
    ws.append(["Résultats par circonscriptions législatives"])
    ws.append([])
    ws.append(fijas + bloque * 3)
    ws.append([1, "Ain", 1, "1ère circonscription", 80000, 40000, 50.0, 40000, 50.0,
               500, 0.6, 1.2, 100, 0.1, 0.2, 39400, 49.2, 98.5,
               3, "F", "A", "B", "REM", 22000, 27.5, 55.8, "Elu",
               5, "M", "C", "D", "FN", 17400, 21.7, 44.2, None])
    # Fila corta: el exportador omite las celdas vacías del final.
    ws.append(["ZA", "Guadeloupe", 2, "2ème circonscription", 60000, 30000, 50.0, 30000, 50.0,
               400, 0.6, 1.3, 100, 0.1, 0.3, 29500, 49.1, 98.3,
               1, "M", "E", "F", "DVG", 15000, 25.0, 50.8, "Elu",
               2, "F", "G", "H", "DVG", 14500, 24.1, 49.2])
    wb.create_sheet("Elus T2").append(["otra hoja que no se lee"])
    buf = io.BytesIO()
    wb.save(buf)

    p = fr.parse([_descarga(URL_2017_T2, buf.getvalue(), "xlsx")], 2017)
    assert {c.codigo for c in p.circunscripciones} == {"0101", "97102"}
    assert {c.codigo: c.nombre for c in p.circunscripciones}["0101"] == "Ain – 1ère circonscription"
    assert _fila(p, "0101", "REM").escanos == 1 and _fila(p, "0101", "FN").escanos == 0
    assert _fila(p, "97102", "DVG").votos == 29500
    assert _fila(p, "97102", "DVG").escanos == 1
    assert all(f.vuelta == 2 for f in p.filas)
    assert {x.sigla: x.nombre for x in p.partidos}["REM"] == "La République en marche"


def test_2017_sin_openpyxl_no_rompe_la_importacion():
    # El import es perezoso: `fr` ya está importado arriba sin openpyxl.
    assert fr.PARSERS[2017] is fr.parse_2017


# ── Geometría ────────────────────────────────────────────────────────────────

def test_parse_geometria_normaliza_codigos_en_letras():
    pytest.importorskip("shapely")
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature",
             "properties": {"codeDepartement": "ZA", "nomDepartement": "Guadeloupe",
                            "codeCirconscription": "ZA01",
                            "nomCirconscription": "1ère circonscription"},
             "geometry": {"type": "Polygon",
                          "coordinates": [[[-61.8, 16.0], [-61.5, 16.0], [-61.5, 16.3],
                                           [-61.8, 16.0]]]}},
            {"type": "Feature",
             "properties": {"codeDepartement": "01", "nomDepartement": "Ain",
                            "codeCirconscription": "0101",
                            "nomCirconscription": "1ère circonscription"},
             "geometry": {"type": "MultiPolygon",
                          "coordinates": [[[[5.0, 46.0], [5.5, 46.0], [5.5, 46.4], [5.0, 46.0]]],
                                          [[[5.6, 46.0], [5.8, 46.0], [5.8, 46.2], [5.6, 46.0]]]]}},
        ],
    }
    url = f"{STATIC}/contours-geographiques-des-circonscriptions-legislatives/x/p10.geojson"
    formas = fr.parse_geometria(
        [_descarga(url, json.dumps(geojson).encode("utf-8"), "geojson")], 2024
    )
    assert {f.codigo for f in formas} == {"97101", "0101"}
    por_codigo = {f.codigo: f for f in formas}
    assert por_codigo["97101"].nombre == "Guadeloupe – 1ère circonscription"
    assert por_codigo["97101"].geom.geom_type == "Polygon"
    assert por_codigo["0101"].geom.geom_type == "MultiPolygon"
    assert por_codigo["0101"].geom.is_valid


def test_parse_geometria_repara_anillos_que_se_tocan():
    pytest.importorskip("shapely")
    # Un «lazo»: el anillo pasa dos veces por (1, 1). Inválido en la fuente (0205…).
    lazo = {"type": "FeatureCollection", "features": [
        {"type": "Feature",
         "properties": {"codeCirconscription": "0205", "nomCirconscription": "5ème"},
         "geometry": {"type": "Polygon",
                      "coordinates": [[[0, 0], [1, 1], [2, 0], [2, 2], [1, 1], [0, 2], [0, 0]]]}},
    ]}
    (forma,) = fr.parse_geometria(
        [_descarga("https://x/p10.geojson", json.dumps(lazo).encode(), "geojson")], 2024
    )
    assert forma.geom.is_valid
    assert forma.geom.geom_type == "MultiPolygon" and len(forma.geom.geoms) == 2
    assert forma.geom.area == pytest.approx(2.0)


# ── Resolución por la API y caché ────────────────────────────────────────────

@dataclasses.dataclass
class _Resp:
    url: str
    status: int
    content: bytes
    headers: dict[str, str]


class _SesionFalsa:
    """Responde a la API de data.gouv y a los ficheros desde diccionarios."""

    def __init__(self, api: dict[str, dict], ficheros: dict[str, bytes]):
        self.api = api
        self.ficheros = ficheros
        self.peticiones: list[str] = []

    def get(self, url: str, *, params: dict | None = None) -> _Resp:
        self.peticiones.append(url)
        if url in self.api:
            return _Resp(url, 200, json.dumps(self.api[url]).encode(),
                         {"Content-Type": "application/json"})
        if url in self.ficheros:
            return _Resp(url, 200, self.ficheros[url], {"Content-Type": "text/csv; charset=x"})
        raise AssertionError(f"petición inesperada: {url}")


def _api_2024() -> dict[str, dict]:
    t1 = fr.API_DATASET.format(slug=fr.RECURSOS[(2024, 1)].dataset)
    t2 = fr.API_DATASET.format(slug=fr.RECURSOS[(2024, 2)].dataset)
    return {
        t1: {"license": "notspecified", "resources": [
            {"format": "csv", "url": "https://x/1er-tour/cand.csv",
             "title": "CSV - Résultats par circonscription - Une ligne par candidat"},
            {"format": "csv", "url": "https://x/1er-tour/circo.csv",
             "title": "CSV - Résultats par circonscription - Une ligne par circonscription"},
            {"format": "xlsx", "url": "https://x/1er-tour/circo.xlsx",
             "title": "XLSX - Résultats par circonscription - Une ligne par circonscription"},
        ]},
        t2: {"license": "lov2", "resources": [
            {"format": "csv", "url": "https://x/2nd-tour/communes.csv",
             "title": "resultats-definitifs-par-commune.csv"},
            {"format": "xlsx", "url": "https://x/2nd-tour/circo.xlsx",
             "title": "resultats-definitifs-par-circonscription.xlsx"},
            {"format": "csv", "url": "https://x/2nd-tour/circo.csv",
             "title": "resultats-definitifs-par-circonscription.csv"},
        ]},
    }


def test_resolver_recurso_elige_por_formato_y_titulo():
    sesion = _SesionFalsa(_api_2024(), {})
    assert fr.resolver_recurso(sesion, fr.RECURSOS[(2024, 1)]) == "https://x/1er-tour/circo.csv"
    assert fr.resolver_recurso(sesion, fr.RECURSOS[(2024, 2)]) == "https://x/2nd-tour/circo.csv"


def test_resolver_recurso_no_tolera_ambiguedad():
    api = _api_2024()
    sesion = _SesionFalsa(api, {})
    # «par circonscription» lo llevan los dos CSV (por candidato y por circo).
    ambiguo = dataclasses.replace(
        fr.RECURSOS[(2024, 1)], contiene=("par circonscription",), excluye=()
    )
    with pytest.raises(ValueError, match="2 recursos"):
        fr.resolver_recurso(sesion, ambiguo)


def test_descargar_cachea_bajo_elecciones_fr(tmp_path):
    ficheros = {
        "https://x/1er-tour/circo.csv": CSV_2024_T1.read_bytes(),
        "https://x/2nd-tour/circo.csv": b"cabecera\r\n",
    }
    sesion = _SesionFalsa(_api_2024(), ficheros)
    descargas = fr.descargar(sesion, 2024, tmp_path)
    assert [d.url for d in descargas] == list(ficheros)
    assert [fr.vuelta_de_url(d.url) for d in descargas] == [1, 2]
    assert descargas[0].content == CSV_2024_T1.read_bytes()
    assert descargas[0].http_status == 200 and descargas[0].content_type == "text/csv"
    assert (tmp_path / "elecciones_fr" / "legislatives_2024_t1.csv").exists()
    assert (tmp_path / "elecciones_fr" / "legislatives_2024_t2.csv").exists()
    n_ficheros = sum(1 for u in sesion.peticiones if u in ficheros)
    assert n_ficheros == 2

    # Segunda vez: la API se consulta (las URL cambian de hash) pero el fichero no.
    otra_vez = fr.descargar(sesion, 2024, tmp_path)
    assert sum(1 for u in sesion.peticiones if u in ficheros) == 2
    assert otra_vez[0].content == descargas[0].content
    assert otra_vez[0].http_status is None


def test_descargar_anio_desconocido():
    with pytest.raises(ValueError):
        fr.descargar(_SesionFalsa({}, {}), 2012, Path("/nonexistent"))
