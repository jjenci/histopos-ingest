"""Tests del adaptador Bundestagswahl (kerg2 de la Bundeswahlleiterin).

Solo lógica pura: nada toca la red ni la BD. El recorte
`fixtures/de_kerg2_2021_recorte.csv` es un trozo byte a byte del `kerg2.csv`
oficial de 2021 (versión reeditada tras la repetición parcial de Berlín):
preámbulo y cabecera tal cual, TODAS las filas del Bund (99) y de los 16 Länder
y las de los 11 Wahlkreise de Schleswig-Holstein (001-011). Así las dos sumas
de control se pueden comprobar de verdad: Bund = Σ Länder (Zweitstimme) y
Land 01 = Σ sus Wahlkreise.

Lo que se fija son trampas que fallan EN SILENCIO: el preámbulo que cambia de
largo, los independientes que vienen uno a uno, las celdas vacías que no son
ceros, los escaños de 2025 que no se deducen de la pluralidad y el shapefile
de 2017 sin `.cpg`.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import pytest

from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.sources import de_elecciones as de
from datamaps_ingest.sources.elecciones_base import (
    Descarga,
    ValidacionError,
    validar,
)

FIXTURE = Path(__file__).parent / "fixtures" / "de_kerg2_2021_recorte.csv"
WAHLKREISE_SH = [f"{n:03d}" for n in range(1, 12)]


@pytest.fixture(scope="module")
def recorte() -> bytes:
    return FIXTURE.read_bytes()


@pytest.fixture(scope="module")
def registros(recorte) -> list[dict[str, str]]:
    return de.leer_kerg2(recorte)


@pytest.fixture(scope="module")
def parseado(recorte):
    return de.parse([_descarga(recorte)], 2021)


def _descarga(content: bytes, url: str = de.URL_KERG2[2021]) -> Descarga:
    return Descarga(url=url, content=content, content_type="text/csv", extension="csv")


# ── Lectura del fichero ───────────────────────────────────────────────────────

def test_detecta_la_cabecera_pese_al_preambulo(recorte, registros) -> None:
    assert recorte.startswith(b"\xef\xbb\xbf")               # UTF-8 con BOM
    assert len(recorte) < 200 * 1024
    assert registros[0]["Wahlart"] == "BT"                 # el BOM no se pega a la 1ª clave
    assert registros[0]["Gebietsart"] == "Bund"
    assert set(registros[0]) >= {
        "Gebietsart", "Gebietsnummer", "Gebietsname", "UegGebietsnummer",
        "Gruppenart", "Gruppenname", "Stimme", "Anzahl",
    }
    assert "Gewählt" not in registros[0]                    # 2021 trae 18 columnas


def test_la_cabecera_puede_estar_en_otra_linea(recorte) -> None:
    """El preámbulo no es contractual: con una línea más (o menos) se lee igual."""
    con_linea_extra = recorte.replace(b"\nStatus:;", b"\nNota: nueva linea;\nStatus:;", 1)
    assert len(de.leer_kerg2(con_linea_extra)) == len(de.leer_kerg2(recorte))


def test_evidencia_de_licencia_es_la_segunda_linea(recorte, parseado) -> None:
    assert parseado.evidencia_licencia == (
        "Datenlizenz Deutschland – Namensnennung – Version 2.0 "
        "(https://www.govdata.de/dl-de/by-2-0)"
    )
    assert de.evidencia_licencia(recorte) == parseado.evidencia_licencia


# ── Circunscripciones ─────────────────────────────────────────────────────────

def test_wahlkreise_en_dos_tiers_y_laender_en_el_segundo(parseado) -> None:
    t1 = [c for c in parseado.circunscripciones if c.tier == 1]
    t2_wk = [c for c in parseado.circunscripciones if c.tier == 2 and c.esquema_existente is None]
    laender = [c for c in parseado.circunscripciones if c.esquema_existente is not None]

    assert [c.codigo for c in t1] == WAHLKREISE_SH
    assert [c.codigo for c in t2_wk] == WAHLKREISE_SH
    assert all(c.escanos == 1 and c.codigo_padre == "DE-SH" for c in t1)
    assert all(c.escanos is None and c.codigo_padre == "DE-SH" for c in t2_wk)
    assert t1[0].nombre == "Flensburg – Schleswig"

    assert len(laender) == 16
    assert all(c.tier == 2 and c.escanos is None for c in laender)
    sh = next(c for c in laender if c.codigo == "DE-SH")
    assert sh.nombre == "Schleswig-Holstein"
    assert sh.esquema_existente == ("iso_3166_2", "DE-SH")
    assert {c.codigo for c in laender} == set(de.LAND_ISO.values())


def test_codigos() -> None:
    assert de.codigo_wahlkreis("1") == de.codigo_wahlkreis("001") == de.codigo_wahlkreis(1) == "001"
    assert de.codigo_land("1") == de.codigo_land("01") == "DE-SH"
    assert de.codigo_land("16") == "DE-TH"
    with pytest.raises(ValueError):
        de.codigo_land("17")


# ── Filas ─────────────────────────────────────────────────────────────────────

def test_el_ganador_del_erststimme_se_lleva_el_escano_y_los_demas_cero(parseado, registros) -> None:
    # Flensburg – Schleswig 2021: GRÜNE 50.231 frente a CDU 41.721.
    t1_001 = {f.sigla: f for f in parseado.filas if f.tier == 1 and f.circ_codigo == "001"}
    assert t1_001["GRÜNE"].votos == 50231
    assert t1_001["GRÜNE"].escanos == 1
    assert t1_001["CDU"].escanos == 0
    assert all(f.escanos == 0 for s, f in t1_001.items() if s != "GRÜNE")
    assert sum(f.escanos for f in parseado.filas if f.tier == 1) == len(WAHLKREISE_SH)

    ganadores = de.ganadores_erststimme(registros)
    assert ganadores["001"] == "GRÜNE"
    assert set(ganadores) == set(WAHLKREISE_SH)
    assert set(ganadores.values()) <= {"GRÜNE", "SPD", "CDU"}


def test_zweitstimme_de_los_wahlkreise_suma_la_del_land(parseado) -> None:
    por_wk: dict[str, int] = defaultdict(int)
    for f in parseado.filas:
        if f.tier == 2 and f.circ_codigo in WAHLKREISE_SH:
            por_wk[f.sigla] += f.votos
    land = {f.sigla: f.votos for f in parseado.filas if f.tier == 2 and f.circ_codigo == "DE-SH"}
    assert land                                            # hay filas de Land
    assert dict(por_wk) == land
    assert land["SPD"] == 494055


def test_zweitstimme_del_bund_es_la_suma_de_los_laender(registros) -> None:
    assert de.comprobar_bund(registros) == {}
    # Y detecta un descuadre: la fila de Zweitstimme del SPD en un Land, alterada.
    alterados = [dict(r) for r in registros]
    fila = next(r for r in alterados if r["Gebietsart"] == "Land" and r["Gebietsnummer"] == "01"
                and r["Gruppenname"] == "SPD" and r["Stimme"] == "2")
    fila["Anzahl"] = str(int(fila["Anzahl"]) + 1)
    assert de.comprobar_bund(alterados) == {"SPD": (11901558, 11901559)}


def test_parse_aborta_si_el_bund_no_cuadra(recorte) -> None:
    roto = recorte.replace(b"BT;26.09.2021;Bund;99;Bundesgebiet;;;Partei;SPD;2;2;11901558;",
                           b"BT;26.09.2021;Bund;99;Bundesgebiet;;;Partei;SPD;2;2;11901559;", 1)
    assert roto != recorte
    with pytest.raises(ValidacionError, match="SPD"):
        de.parse([_descarga(roto)], 2021)


def test_independientes_agregados_en_una_sigla(parseado, registros) -> None:
    # En SH 2021 hubo un independiente con 609 Erststimmen (Land) — fila a fila
    # en el kerg2 (`EB: Apellido`), una sigla aquí.
    assert not any(f.sigla.startswith("EB") for f in parseado.filas)
    eb = [f for f in parseado.filas if f.sigla == de.SIGLA_EINZELBEWERBER]
    assert eb and all(f.tier == 1 for f in eb)             # solo tienen Erststimme
    assert sum(f.votos for f in eb) == 609
    assert all(f.escanos == 0 for f in eb)
    partido = next(p for p in parseado.partidos if p.sigla == de.SIGLA_EINZELBEWERBER)
    assert partido.nombre == "Einzelbewerber/Wählergruppe"
    # Y las filas de Land/Bund de los independientes (Stimme 1) no se cargan.
    assert not any(f.sigla == de.SIGLA_EINZELBEWERBER and f.tier == 2 for f in parseado.filas)


def test_celdas_vacias_no_son_ceros(parseado) -> None:
    # 'Die PARTEI' no presentó candidato en el Wahlkreis 001: Anzahl vacío en
    # Stimme=1 y 1.844 en Stimme=2.
    t1 = {f.sigla for f in parseado.filas if f.tier == 1 and f.circ_codigo == "001"}
    t2 = {f.sigla: f.votos for f in parseado.filas if f.tier == 2 and f.circ_codigo == "001"}
    assert "Die PARTEI" not in t1
    assert t2["Die PARTEI"] == 1844
    assert all(f.votos >= 0 for f in parseado.filas)


def test_las_filas_del_land_con_stimme_1_no_se_cargan(parseado) -> None:
    assert not any(f.tier == 1 and f.circ_codigo.startswith("DE-") for f in parseado.filas)
    assert not any(f.circ_codigo == "99" for f in parseado.filas)


def test_partidos_uno_por_sigla_y_todos_los_de_las_filas(parseado) -> None:
    siglas = [p.sigla for p in parseado.partidos]
    assert len(siglas) == len(set(siglas))
    assert set(siglas) == {f.sigla for f in parseado.filas}
    assert siglas[:3] == ["CDU", "SPD", "AfD"]             # Gruppenreihenfolge, no alfabético
    assert all(p.nombre == p.sigla for p in parseado.partidos if p.sigla != de.SIGLA_EINZELBEWERBER)


def test_validar_pasa_con_la_meta_ajustada_al_recorte(parseado) -> None:
    meta = replace(de.elecciones()[2021], n_circunscripciones=11, escanos_tier1=11)
    conteos = validar(meta, parseado)
    assert conteos["circunscripciones_tier1"] == 11
    assert conteos["circunscripciones"] == 11 + 11 + 16
    assert conteos["escanos_tier1"] == 11


# ── 2025: la columna Gewählt ──────────────────────────────────────────────────

CABECERA_2025 = (
    "Wahlart;Wahltag;Gebietsart;Gebietsnummer;Gebietsname;UegGebietsart;UegGebietsnummer;"
    "Gruppenart;Gruppenname;Gruppenreihenfolge;Stimme;Anzahl;Prozent;VorpAnzahl;VorpProzent;"
    "DiffProzent;DiffProzentPkt;Bemerkung;Gewählt"
)


def _kerg2_2025(gewaehlt_001: str, con_columna: bool = True) -> bytes:
    """Dos Wahlkreise de SH con la cabecera de 2025. En el 001 gana la CDU por
    pluralidad; `gewaehlt_001` dice quién se llevó de verdad el escaño."""
    cab = CABECERA_2025 if con_columna else CABECERA_2025.rsplit(";", 1)[0]

    def fila(art, nr, nombre, ueg, uegnr, gart, gname, stimme, anzahl, gew):
        campos = ["BT", "23.02.2025", art, nr, nombre, ueg, uegnr, gart, gname, "1",
                  stimme, anzahl, "", "", "", "", "", ""]
        if con_columna:
            campos.append(gew)
        return ";".join(campos)

    filas = [
        "(c) Die Bundeswahlleiterin, Wiesbaden 2025;;;;;;;;;;;;;;;;;;",
        "Datenlizenz Deutschland – Namensnennung – Version 2.0 (https://www.govdata.de/dl-de/by-2-0);;",
        ";;", cab,
    ]
    for stimme in ("1", "2"):
        filas.append(fila("Land", "01", "Schleswig-Holstein", "BUND", "99", "Partei", "CDU",
                          stimme, "100", ""))
        filas.append(fila("Land", "01", "Schleswig-Holstein", "BUND", "99", "Partei", "SPD",
                          stimme, "90", ""))
    for nr, cdu, spd, gew in (("001", "60", "40", gewaehlt_001), ("002", "40", "50", "SPD")):
        filas.append(fila("Wahlkreis", nr, f"WK {nr}", "LAND", "01", "System-Gruppe",
                          "Wahlberechtigte", "", "1000", gew))
        for sigla, n in (("CDU", cdu), ("SPD", spd)):
            filas.append(fila("Wahlkreis", nr, f"WK {nr}", "LAND", "01", "Partei", sigla,
                              "1", n, gew))
            filas.append(fila("Wahlkreis", nr, f"WK {nr}", "LAND", "01", "Partei", sigla,
                              "2", n, gew))
    return ("﻿" + "\n".join(filas) + "\n").encode("utf-8")


def test_2025_el_escano_sale_de_gewaehlt_no_de_la_pluralidad() -> None:
    # Flensburg – Schleswig 2025: la CDU ganó el Wahlkreis y se quedó sin escaño.
    p = de.parse([_descarga(_kerg2_2025("–"), de.URL_KERG2[2025])], 2025)
    t1 = {(f.circ_codigo, f.sigla): f.escanos for f in p.filas if f.tier == 1}
    assert t1 == {("001", "CDU"): 0, ("001", "SPD"): 0, ("002", "CDU"): 0, ("002", "SPD"): 1}
    assert de.ganadores_erststimme(de.leer_kerg2(_kerg2_2025("–")))["001"] == "CDU"

    p = de.parse([_descarga(_kerg2_2025("CDU"), de.URL_KERG2[2025])], 2025)
    t1 = {(f.circ_codigo, f.sigla): f.escanos for f in p.filas if f.tier == 1}
    assert t1[("001", "CDU")] == 1 and t1[("001", "SPD")] == 0


def test_2025_sin_columna_gewaehlt_no_se_inventan_escanos() -> None:
    p = de.parse([_descarga(_kerg2_2025("", con_columna=False), de.URL_KERG2[2025])], 2025)
    assert all(f.escanos is None for f in p.filas if f.tier == 1)
    assert de.gewaehlt_por_wahlkreis(de.leer_kerg2(_kerg2_2025("", con_columna=False))) is None


def test_gewaehlt_por_wahlkreis() -> None:
    assert de.gewaehlt_por_wahlkreis(de.leer_kerg2(_kerg2_2025("–"))) == {"001": None, "002": "SPD"}


def test_empate_en_el_erststimme_se_lanza() -> None:
    registros = de.leer_kerg2(_kerg2_2025("", con_columna=False))
    for r in registros:
        if r["Gebietsnummer"] == "001" and r["Stimme"] == "1" and r["Gruppenart"] == "Partei":
            r["Anzahl"] = "50"
    with pytest.raises(ValidacionError, match="empate"):
        de.ganadores_erststimme(registros)


# ── Metadatos y descarga ──────────────────────────────────────────────────────

def test_elecciones() -> None:
    e = de.elecciones()
    assert sorted(e) == [2017, 2021, 2025]
    assert e[2025].slug == "de-bundestag-2025-02-23"
    assert e[2025].esquema_circ == "de_wahlkreis_2025"
    # 2025: 23 Wahlkreise sin escaño directo (Zweitstimmendeckung) → 276, no 299.
    assert e[2025].escanos_totales == 630 and e[2025].escanos_tier1 == 276
    assert e[2021].escanos_totales == 736 and e[2021].escanos_tier1 == 299
    assert e[2017].escanos_totales == 709 and e[2017].n_circunscripciones == 299
    assert all(m.jurisdiccion_id == "DE-BT" and m.source_id == de.SOURCE_ID for m in e.values())
    assert (de.SOURCE_ID, de.SOURCE_ID_GEOMETRIA, de.AGENT_NAME, de.PARSER_VERSION) == (
        "bundeswahlleiterin_kerg", "bundeswahlleiterin_wahlkreise_geometrie",
        "de_elecciones", "1.0",
    )


def test_2013_queda_fuera(tmp_path) -> None:
    with pytest.raises(ValueError, match="2013"):
        de.descargar(_SesionFalsa({}), 2013, tmp_path)
    with pytest.raises(ValueError, match="2013"):
        de.parse([], 2013)


class _SesionFalsa:
    """Responde a `get` por URL y apunta lo que se le pidió."""

    def __init__(self, respuestas: dict[str, bytes]) -> None:
        self.respuestas = respuestas
        self.peticiones: list[str] = []

    def get(self, url: str, *, params: dict | None = None) -> PoliteResponse:
        self.peticiones.append(url)
        return PoliteResponse(url=url, status=200, content=self.respuestas[url],
                              headers={"Content-Type": "text/csv; charset=utf-8"})


def test_descargar_cachea_en_disco(tmp_path, recorte) -> None:
    s = _SesionFalsa({de.URL_KERG2[2021]: recorte})
    (d,) = de.descargar(s, 2021, tmp_path)
    assert d.url == de.URL_KERG2[2021] and d.content == recorte and d.http_status == 200
    assert d.extension == "csv" and d.content_type.startswith("text/csv")
    assert (tmp_path / de.SUBDIR_CACHE / "btw21_kerg2.csv").read_bytes() == recorte

    (d2,) = de.descargar(s, 2021, tmp_path)
    assert s.peticiones == [de.URL_KERG2[2021]]              # la 2ª vez no va a la red
    assert d2.content == recorte and d2.http_status is None


# ── Geometría ─────────────────────────────────────────────────────────────────

PAGINA_2021 = de.URL_PAGINA_GEOMETRIA[2021]


def _enlace(uuid: str, fichero: str, texto: str) -> str:
    """Un enlace tal y como lo escribe la página de descargas: relativo a `/dam/jcr/`."""
    return f'<a href="../../../dam/jcr/{uuid}/{fichero}">{texto}</a>'


# Enlaces reales (2026-10-07) de las páginas de 2021 y 2025.
HTML_2021 = "\n".join([
    _enlace("f0ce06a7-188c-4ef3-b49b-5a66719d2b46", "btw21_geometrie_wahlkreise_vg250_shp.zip",
            "nicht generalisiert"),
    _enlace("4238f883-5a9b-4da6-a4d5-ac86f3752b88", "btw21_geometrie_wahlkreise_vg250_geo_shp.zip",
            "nicht generalisiert"),
    _enlace("8794eadd-fc0c-4889-a233-2ccae3b4cf5e", "btw21_geometrie_wahlkreise_geo_shp.zip",
            "generalisiert"),
    _enlace("87bf809f-d778-493d-8de8-77ebee2af9c6", "btw21_geometrie_wahlkreise_kml.zip", "KML"),
])
HTML_2025 = "\n".join([
    _enlace("b3656fdd-eb0c-4721-ba02-9e7fdf558475", "btw25_geometrie_wahlkreise_vg250_shp.zip",
            "nicht generalisiert"),
    _enlace("a3b60aa9-8fa5-4223-9fb4-0a3a3cebd7d1", "btw25_geometrie_wahlkreise_vg250_shp_geo.zip",
            "nicht generalisiert"),
])


def test_descubre_el_shapefile_wgs84_y_resuelve_la_url_relativa() -> None:
    url, wgs84 = de.descubrir_url_geometria(HTML_2021, PAGINA_2021)
    assert url == ("https://www.bundeswahlleiterin.de/dam/jcr/4238f883-5a9b-4da6-a4d5-ac86f3752b88/"
                   "btw21_geometrie_wahlkreise_vg250_geo_shp.zip")
    assert wgs84
    # 2025 lo llama `_shp_geo` en vez de `_geo_shp`.
    url, wgs84 = de.descubrir_url_geometria(HTML_2025, de.URL_PAGINA_GEOMETRIA[2025])
    assert url.endswith("btw25_geometrie_wahlkreise_vg250_shp_geo.zip") and wgs84


def test_sin_variante_geo_cae_a_la_utm_y_sin_nada_lanza_nombrando_la_pagina() -> None:
    solo_utm = HTML_2021.splitlines()[0]
    url, wgs84 = de.descubrir_url_geometria(solo_utm, PAGINA_2021)
    assert url.endswith("btw21_geometrie_wahlkreise_vg250_shp.zip") and not wgs84
    with pytest.raises(RuntimeError, match=PAGINA_2021):
        de.descubrir_url_geometria("<html>nada</html>", PAGINA_2021)


def test_descargar_geometria_descubre_y_baja(tmp_path) -> None:
    zip_url = ("https://www.bundeswahlleiterin.de/dam/jcr/4238f883-5a9b-4da6-a4d5-ac86f3752b88/"
               "btw21_geometrie_wahlkreise_vg250_geo_shp.zip")
    s = _SesionFalsa({PAGINA_2021: HTML_2021.encode(), zip_url: b"PK\x05\x06" + b"\0" * 18})
    (d,) = de.descargar_geometria(s, 2021, tmp_path)
    assert s.peticiones == [PAGINA_2021, zip_url]
    assert d.url == zip_url and d.extension == "zip"
    assert (tmp_path / de.SUBDIR_CACHE / "btw21_geometrie_wahlkreise_vg250_geo_shp.zip").exists()


def _shapefile_zip(tmp_path: Path, *, cpg: bool, epsg: int) -> bytes:
    """Dos Wahlkreise sintéticos en el CRS pedido, escritos en cp1252 y, si
    `cpg=False`, sin el `.cpg` que lo declara (como el ZIP real de 2017)."""
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box

    gdf = gpd.GeoDataFrame(
        {"WKR_NR": [1, 2], "WKR_NAME": ["Flensburg – Schleswig", "Nordfriesland"],
         "LAND_NR": ["01", "01"], "LAND_NAME": ["Schleswig-Holstein"] * 2},
        geometry=[box(9.0, 54.5, 9.5, 54.9), box(8.5, 54.3, 9.0, 54.7)], crs="EPSG:4326",
    ).to_crs(f"EPSG:{epsg}")
    carpeta = tmp_path / f"shp_{epsg}_{cpg}"
    carpeta.mkdir()
    gdf.to_file(carpeta / "wk.shp", encoding="cp1252")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for p in sorted(carpeta.iterdir()):
            if p.suffix.lower() == ".cpg" and not cpg:
                continue
            zf.write(p, p.name)
    return buf.getvalue()


@pytest.mark.parametrize("cpg", [True, False])
def test_parse_geometria_reproyecta_y_lee_el_dbf_sin_cpg_como_cp1252(tmp_path, cpg) -> None:
    content = _shapefile_zip(tmp_path, cpg=cpg, epsg=25832)
    d = Descarga(url="x.zip", content=content, content_type="application/zip", extension="zip")
    formas = de.parse_geometria([d], 2017, n_esperado=2)
    assert [f.codigo for f in formas] == ["001", "002"]
    assert formas[0].nombre == "Flensburg – Schleswig"      # con cpg o sin él
    assert formas[0].geom.geom_type in {"Polygon", "MultiPolygon"}
    minx, miny, maxx, maxy = formas[0].geom.bounds
    assert 8.9 < minx < 9.6 and 54.4 < miny < 55.0           # grados, no metros UTM


def test_parse_geometria_exige_el_numero_de_wahlkreise(tmp_path) -> None:
    content = _shapefile_zip(tmp_path, cpg=True, epsg=4326)
    d = Descarga(url="x.zip", content=content, content_type="application/zip", extension="zip")
    with pytest.raises(ValidacionError, match="299"):
        de.parse_geometria([d], 2021)


def test_el_recorte_sigue_siendo_csv_valido(recorte) -> None:
    """Guarda contra un recorte mal cortado: todas las filas con el mismo nº de campos."""
    texto = recorte.decode("utf-8-sig")
    lineas = texto.splitlines()
    cab = next(i for i, linea in enumerate(lineas) if linea.startswith("Wahlart"))
    n = len(lineas[cab].split(";"))
    for fila in csv.reader(lineas[cab + 1:], delimiter=";"):
        assert len(fila) == n
