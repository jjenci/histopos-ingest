"""Tests de la fuente Ministero dell'Interno — Camera dei deputati (IT-CD).

Solo lógica pura: parseo de los dos ZIP (2018 en TXT, 2022 en CSV), códigos de
colegio, siglas de coalición y la geometría ISTAT contra un shapefile sintético.
Nada toca la red ni la BD.

**De dónde salen las filas.** Los fixtures son recortes literales de los ZIP
reales (`camera-20180304.zip`, `camera-20220925.zip`, bajados el 2026-10-07):
el plurinominale PIEMONTE 1 - 01 (2018) / P01 (2022) con todos sus uninominali,
listas y candidatos, el uninominale de Valle d'Aosta (tres comuni en 2022) y la
ripartizione Estero EUROPA de 2018. Se re-empaquetan como ZIP en memoria para que
`parse` los lea igual que al ZIP oficial.

Lo que se fija son las trampas que fallan EN SILENCIO: los votos del candidato
repetidos por cada lista que lo apoya (sumarlos cuadruplica a las coaliciones),
los enteros con `,00`, la numeración de 2018 por circoscrizione, los escaños de
lista de 2022 que solo existen como flag por candidato, la etiqueta truncada sin
cerrar el paréntesis y los nombres bilingües de ISTAT.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.sources import elecciones_base as eb
from datamaps_ingest.sources import it_elecciones as it

FIXTURES = Path(__file__).parent / "fixtures"


def _zip_de_carpeta(carpeta: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(carpeta.iterdir()):
            zf.write(f, f.name)
    return buf.getvalue()


def _descarga(anio: int) -> eb.Descarga:
    content = _zip_de_carpeta(FIXTURES / f"it_camera_{anio}_recorte")
    return eb.Descarga(url=it.URLS[anio], content=content,
                       content_type="application/zip", extension="zip")


@pytest.fixture(scope="module")
def p2018() -> eb.Parseado:
    return it.parse([_descarga(2018)], 2018)


@pytest.fixture(scope="module")
def p2022() -> eb.Parseado:
    return it.parse([_descarga(2022)], 2022)


def _fila(p: eb.Parseado, circ: str, tier: int, **cond) -> eb.Fila:
    filas = [f for f in p.filas if f.circ_codigo == circ and f.tier == tier
             and all(getattr(f, k) == v for k, v in cond.items())]
    assert len(filas) == 1, filas
    return filas[0]


# ── Contrato ─────────────────────────────────────────────────────────────────

def test_constantes_y_elecciones():
    assert it.SOURCE_ID == "interno_eligendo_camera"
    assert it.AGENT_NAME == "it_elecciones"
    assert it.JURISDICCION == "IT-CD"
    assert it.SOURCE_ID_GEOMETRIA == "istat_collegi_elettorali"
    e = it.elecciones()
    assert set(e) == {2018, 2022}
    assert e[2018].slug == "it-camera-2018-03-04"
    assert e[2018].fecha == date(2018, 3, 4)
    assert (e[2018].escanos_totales, e[2018].n_circunscripciones, e[2018].escanos_tier1) == (
        630, 232, 232)
    assert (e[2022].escanos_totales, e[2022].n_circunscripciones, e[2022].escanos_tier1) == (
        400, 147, 147)
    assert e[2018].esquema_circ != e[2022].esquema_circ


# ── Códigos y siglas ─────────────────────────────────────────────────────────

@pytest.mark.parametrize(("prefijo", "etiqueta", "codigo"), [
    ("U", "PIEMONTE 1 - U03 (COLLEGNO)", "U:PIEMONTE 1-U03"),
    ("P", "PIEMONTE 1 - P01", "P:PIEMONTE 1-P01"),
    ("P", "PIEMONTE 1 - 01", "P:PIEMONTE 1-01"),
    ("U", "Piemonte 1 - 06", "U:PIEMONTE 1-06"),                       # ISTAT 2017
    ("U", "Piemonte 1 - U01", "U:PIEMONTE 1-U01"),                     # ISTAT 2020
    ("P", "TRENTINO-ALTO ADIGE/SÜDTIROL - P01", "P:TRENTINO-ALTO ADIGE/SUDTIROL-P01"),
    ("U", "Valle d'Aosta/Vallée d'Aoste - 01", "U:VALLE D'AOSTA-01"),
    ("U", "Valle d'aosta/Vallée d'Aoste - U01", "U:VALLE D'AOSTA-U01"),
    ("U", "VALLE D'AOSTA - 01", "U:VALLE D'AOSTA-01"),
    # Truncada en la fuente, sin cerrar el paréntesis (trampa 6).
    ("U", "PIEMONTE 1 - U02 (TORINO: CIRCOSCRIZIONE 3 - SAN PAOLO - BORGATA", "U:PIEMONTE 1-U02"),
    ("U", "LAZIO 1  -  U05 (ROMA)", "U:LAZIO 1-U05"),
])
def test_codigo_colegio(prefijo, etiqueta, codigo):
    assert it.codigo_colegio(prefijo, etiqueta) == codigo


def test_codigo_colegio_sin_formato():
    with pytest.raises(ValueError):
        it.codigo_colegio("U", "U01")


def test_codigo_uninominale_2018_por_circoscrizione():
    # La numeración es por circoscrizione y la etiqueta cambia de forma (trampa 2).
    assert it.codigo_uninominale_2018("PIEMONTE 1", "06 COLLEGNO") == "U:PIEMONTE 1-06"
    assert it.codigo_uninominale_2018("PIEMONTE 1", "05 - IVREA") == "U:PIEMONTE 1-05"
    with pytest.raises(ValueError):
        it.codigo_uninominale_2018("PIEMONTE 1", "COLLEGNO")


def test_sigla_candidatura():
    assert it.sigla_candidatura(["LEGA"]) == ("LEGA", "LEGA")
    assert it.sigla_candidatura([" lega "]) == ("LEGA", "LEGA")
    sigla, nombre = it.sigla_candidatura(["LEGA", "FORZA ITALIA"])
    assert sigla == "COAL:FORZA ITALIA+LEGA" and nombre == "FORZA ITALIA + LEGA"
    # Orden estable: da igual cómo lleguen las listas.
    assert it.sigla_candidatura(["FORZA ITALIA", "LEGA"])[0] == sigla
    # Si no cabe en 60, se abrevian las listas largas y las cortas se dejan.
    listas = ["FORZA ITALIA", "FRATELLI D'ITALIA CON GIORGIA MELONI", "LEGA",
              "NOI CON L'ITALIA - UDC"]
    sigla, nombre = it.sigla_candidatura(listas)
    assert sigla == "COAL:FORZA ITALIA+FDICGM+LEGA+NCLIU"
    assert len(sigla) <= it.MAX_SIGLA
    assert nombre == " + ".join(sorted(listas))
    with pytest.raises(ValueError):
        it.sigla_candidatura([])


# ── 2018 ─────────────────────────────────────────────────────────────────────

def test_2018_circunscripciones(p2018):
    t1 = [c for c in p2018.circunscripciones if c.tier == 1]
    t2 = [c for c in p2018.circunscripciones if c.tier == 2]
    assert sorted(c.codigo for c in t1) == [
        "U:PIEMONTE 1-01", "U:PIEMONTE 1-02", "U:PIEMONTE 1-03", "U:PIEMONTE 1-04",
        "U:PIEMONTE 1-06", "U:VALLE D'AOSTA-01",
    ]
    assert {c.codigo: c.codigo_padre for c in t1} == {
        **{c.codigo: "P:PIEMONTE 1-01" for c in t1 if c.codigo != "U:VALLE D'AOSTA-01"},
        "U:VALLE D'AOSTA-01": None,
    }
    assert all(c.escanos == 1 for c in t1)
    collegno = next(c for c in t1 if c.codigo == "U:PIEMONTE 1-06")
    assert collegno.nombre == "06 COLLEGNO"
    # 7 = LEGA 1 + FI 1 + M5S 2 + PD 2 + LeU 1 (el SEGGI_PRO de ISTAT para este pluri).
    assert {c.codigo: c.escanos for c in t2} == {"P:PIEMONTE 1-01": 7, "P:ESTERO-EUROPA": 5}
    assert next(c for c in t2 if c.codigo == "P:ESTERO-EUROPA").nombre == "ESTERO - EUROPA"


def test_2018_decimal_coma_y_escanos_lista(p2018):
    lega = _fila(p2018, "P:PIEMONTE 1-01", 2, sigla="LEGA")
    assert (lega.votos, lega.escanos) == (106983, 1)          # '106983,00' y '1,00'
    fdi = _fila(p2018, "P:PIEMONTE 1-01", 2, sigla="FRATELLI D'ITALIA CON GIORGIA MELONI")
    assert (fdi.votos, fdi.escanos) == (22910, 0)             # SEGGILISTA vacío
    pd_estero = _fila(p2018, "P:ESTERO-EUROPA", 2, sigla="PARTITO DEMOCRATICO")
    assert (pd_estero.votos, pd_estero.escanos) == (193184, 2)


def test_2018_candidato_no_se_cuenta_por_cada_lista(p2018):
    """GIORGIS va con 4 listas: 4 filas con VOTICAND=49654. Una fila, no 198.616 votos."""
    f = _fila(p2018, "U:PIEMONTE 1-01", 1, escanos=1)
    assert f.votos == 49654
    assert f.sigla == "COAL:+EUROPA+CPL+IEI+PD"
    assert next(p.nombre for p in p2018.partidos if p.sigla == f.sigla) == (
        "+EUROPA + CIVICA POPOLARE LORENZIN + ITALIA EUROPA INSIEME + PARTITO DEMOCRATICO")
    # La suma del uninominale es la real (632.626 en los 5 colegios del pluri),
    # no la de la columna repetida (1.855.360).
    total = sum(f.votos for f in p2018.filas if f.tier == 1 and f.circ_codigo.startswith("U:PIE"))
    assert total == 632626
    # Un solo escaño por uninominale, al que lleva CODTIPOELETTO = 'E'.
    for cod in ("U:PIEMONTE 1-01", "U:PIEMONTE 1-02", "U:PIEMONTE 1-06"):
        assert sum(f.escanos for f in p2018.filas if f.circ_codigo == cod and f.tier == 1) == 1
    collegno = _fila(p2018, "U:PIEMONTE 1-06", 1, escanos=1)
    assert collegno.votos == 58659 and collegno.sigla == "MOVIMENTO 5 STELLE"


def test_2018_valle_d_aosta(p2018):
    f = _fila(p2018, "U:VALLE D'AOSTA-01", 1, escanos=1)
    assert (f.sigla, f.votos) == ("MOVIMENTO 5 STELLE", 15999)
    assert len([x for x in p2018.filas if x.circ_codigo == "U:VALLE D'AOSTA-01"]) == 9


def test_2018_valida(p2018):
    meta = eb.EleccionMeta(
        slug="it-camera-2018-03-04", jurisdiccion_id="IT-CD", fecha=date(2018, 3, 4),
        denominacion="recorte", escanos_totales=6 + 7 + 5, source_id=it.SOURCE_ID,
        esquema_circ="it_collegio_uni_2018", n_circunscripciones=6, escanos_tier1=6,
    )
    conteos = eb.validar(meta, p2018)
    assert conteos["escanos_tier1"] == 6
    assert conteos["escanos"] == 6 + 7 + 5
    assert conteos["circunscripciones"] == 8


def test_2018_votos_inconsistentes_abortan(tmp_path):
    carpeta = FIXTURES / "it_camera_2018_recorte"
    nombre = "Camera2018_Liste&CandidCollUninom.txt"
    texto = (carpeta / nombre).read_text(encoding="utf-8")
    roto = texto.replace('"E";49654,00;"+EUROPA"', '"E";49655,00;"+EUROPA"', 1)
    assert roto != texto
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for f in carpeta.iterdir():
            zf.writestr(f.name, roto if f.name == nombre else f.read_bytes())
    d = eb.Descarga(url="x", content=buf.getvalue(), content_type="application/zip",
                    extension="zip")
    with pytest.raises(ValueError, match="inconsistentes"):
        it.parse([d], 2018)


# ── 2022 ─────────────────────────────────────────────────────────────────────

def test_2022_circunscripciones(p2022):
    t1 = [c for c in p2022.circunscripciones if c.tier == 1]
    t2 = [c for c in p2022.circunscripciones if c.tier == 2]
    assert sorted(c.codigo for c in t1) == [
        "U:PIEMONTE 1-U01", "U:PIEMONTE 1-U02", "U:PIEMONTE 1-U03", "U:VALLE D'AOSTA-U01"]
    u02 = next(c for c in t1 if c.codigo == "U:PIEMONTE 1-U02")
    assert u02.nombre.startswith("PIEMONTE 1 - U02 (TORINO") and not u02.nombre.endswith(")")
    assert u02.codigo_padre == "P:PIEMONTE 1-P01"
    vda = next(c for c in t1 if c.codigo == "U:VALLE D'AOSTA-U01")
    assert vda.nombre == "VALLE D'AOSTA - U01 (AOSTA)" and vda.codigo_padre is None
    assert [(c.codigo, c.nombre, c.escanos) for c in t2] == [
        ("P:PIEMONTE 1-P01", "PIEMONTE 1 - P01", 6)]


def test_2022_escanos_lista_desde_candidatilista(p2022):
    pd = _fila(p2022, "P:PIEMONTE 1-P01", 2,
               sigla="PARTITO DEMOCRATICO - ITALIA DEMOCRATICA E PROGRESSISTA")
    assert (pd.votos, pd.escanos) == (138143, 2)
    fdi = _fila(p2022, "P:PIEMONTE 1-P01", 2, sigla="FRATELLI D'ITALIA CON GIORGIA MELONI")
    assert (fdi.votos, fdi.escanos) == (124405, 1)
    lega = _fila(p2022, "P:PIEMONTE 1-P01", 2, sigla="LEGA PER SALVINI PREMIER")
    assert (lega.votos, lega.escanos) == (42184, 0)
    assert sum(f.votos for f in p2022.filas if f.tier == 2) == 566711


def test_2022_candidato_una_vez_por_comune(p2022):
    """El candidato de coalición va con 4 listas en cada comune de U03: suma por comune, una vez."""
    f = _fila(p2022, "U:PIEMONTE 1-U03", 1, escanos=1)
    assert f.votos == 77315
    assert f.sigla == "COAL:FORZA ITALIA+FDICGM+LPSP+NMLTBU"
    total = sum(f.votos for f in p2022.filas if f.tier == 1 and f.circ_codigo.startswith("U:PIE"))
    assert total == 589714  # la columna repetida sumaría 1.848.454
    # Ganador por pluralidad en cada uninominale (no hay flag de electo en 2022).
    u01 = _fila(p2022, "U:PIEMONTE 1-U01", 1, escanos=1)
    assert (u01.sigla, u01.votos) == ("COAL:+EUROPA+AVES+ICLDMCD+PDIDEP", 81962)
    u02 = _fila(p2022, "U:PIEMONTE 1-U02", 1, escanos=1)
    assert (u02.sigla, u02.votos) == ("COAL:FORZA ITALIA+FDICGM+LPSP+NMLTBU", 68367)
    perdedor = _fila(p2022, "U:PIEMONTE 1-U02", 1, sigla="MOVIMENTO 5 STELLE")
    assert (perdedor.votos, perdedor.escanos) == (26310, 0)


def test_2022_valle_d_aosta(p2022):
    filas = [f for f in p2022.filas if f.circ_codigo == "U:VALLE D'AOSTA-U01"]
    assert len(filas) == 7
    ganador = next(f for f in filas if f.escanos == 1)
    # El contrassegno llega con '?' donde la fuente tenía acentos: se guarda tal cual.
    assert ganador.sigla == "VALLEE D?AOSTE ? AUTONOMIE PROGRES FEDERALISME"
    assert ganador.votos == max(f.votos for f in filas)


def test_2022_valida(p2022):
    meta = eb.EleccionMeta(
        slug="it-camera-2022-09-25", jurisdiccion_id="IT-CD", fecha=date(2022, 9, 25),
        denominacion="recorte", escanos_totales=4 + 6, source_id=it.SOURCE_ID,
        esquema_circ="it_collegio_uni_2022", n_circunscripciones=4, escanos_tier1=4,
    )
    conteos = eb.validar(meta, p2022)
    assert conteos["escanos"] == 10
    assert {p.sigla for p in p2022.partidos} >= {f.sigla for f in p2022.filas}


def test_anio_desconocido():
    with pytest.raises(ValueError):
        it.parse([_descarga(2018)], 2013)


# ── Descarga ─────────────────────────────────────────────────────────────────

class _Sesion:
    def __init__(self, content: bytes, status: int = 200):
        self.content, self.status, self.urls = content, status, []

    def get(self, url, *, params=None):
        self.urls.append(url)
        return PoliteResponse(url=url, status=self.status, content=self.content,
                              headers={"Content-Type": "application/zip"})


def test_descargar_cachea_y_rechaza_html(tmp_path):
    zip_bytes = _zip_de_carpeta(FIXTURES / "it_camera_2018_recorte")
    s = _Sesion(zip_bytes)
    d = it.descargar(s, 2018, tmp_path)
    assert len(d) == 1 and d[0].content == zip_bytes and d[0].http_status == 200
    assert d[0].url == it.URLS[2018]
    assert (tmp_path / "elecciones_it" / "camera-20180304.zip").exists()
    # Segunda vez: de la caché, sin pedir.
    d2 = it.descargar(_Sesion(b"nada"), 2018, tmp_path)
    assert d2[0].content == zip_bytes and d2[0].headers == {"origen": "cache"}
    # Un 200 que no es un ZIP (mantenimiento, captcha) no llega al parser.
    with pytest.raises(RuntimeError, match="no es un ZIP"):
        it.descargar(_Sesion(b"<html>mantenimiento</html>"), 2022, tmp_path)
    with pytest.raises(ValueError):
        it.descargar(s, 2013, tmp_path)
    with pytest.raises(RuntimeError):
        it.descargar_geometria(s, 2013, tmp_path)


# ── Geometría ISTAT ──────────────────────────────────────────────────────────

def test_parse_geometria_shapefile_sintetico(tmp_path):
    """Capas con los nombres y columnas de ISTAT 2020, en UTM 32N, dentro de la
    carpeta anidada del ZIP real; se comprueba el código, el salto de la fila
    fantasma y la reproyección a WGS84."""
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box

    carpeta = tmp_path / "Collegi_Elettorali_BasiGeografiche"
    uni = gpd.GeoDataFrame(
        {"CU20_DEN": ["Piemonte 1 - U01", "Valle d'aosta/Vallée d'Aoste - U01",
                      "Trentino-Alto Adige/Südtirol - U01"]},
        geometry=[box(390000, 4990000, 400000, 5000000), box(360000, 5060000, 370000, 5070000),
                  box(680000, 5120000, 690000, 5130000)],
        crs="EPSG:32632",
    )
    pluri = gpd.GeoDataFrame(
        {"CP20_DEN": [None, "Piemonte 1 - P01"]},
        geometry=[box(360000, 5060000, 370000, 5070000), box(390000, 4990000, 400000, 5000000)],
        crs="EPSG:32632",
    )
    (carpeta / "CAMERA_CollegiUNINOMINALI_2020").mkdir(parents=True)
    (carpeta / "CAMERA_CollegiPLURINOMINALI_2020").mkdir()
    uni.to_file(carpeta / "CAMERA_CollegiUNINOMINALI_2020" / "CAMERA_CollegiUNINOMINALI_2020.shp")
    pluri.to_file(
        carpeta / "CAMERA_CollegiPLURINOMINALI_2020" / "CAMERA_CollegiPLURINOMINALI_2020.shp")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for f in sorted(carpeta.rglob("*")):
            if f.is_file():
                zf.write(f, f.relative_to(tmp_path))
    d = eb.Descarga(url=it.URLS_GEOMETRIA[2022], content=buf.getvalue(),
                    content_type="application/zip", extension="zip")

    formas = it.parse_geometria([d], 2022)
    assert sorted(f.codigo for f in formas) == [
        "P:PIEMONTE 1-P01", "U:PIEMONTE 1-U01", "U:TRENTINO-ALTO ADIGE/SUDTIROL-U01",
        "U:VALLE D'AOSTA-U01",
    ]
    f = next(f for f in formas if f.codigo == "U:PIEMONTE 1-U01")
    assert f.nombre == "Piemonte 1 - U01"
    minx, miny, maxx, maxy = f.geom.bounds
    assert 7.5 < minx < maxx < 8.0 and 45.0 < miny < maxy < 45.2   # grados, no metros
    with pytest.raises(ValueError):
        it.parse_geometria([d], 2013)
