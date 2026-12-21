"""Tests de la fuente IGN/CNIG — Nomenclátor (NGMEP).

Solo lógica pura: parseo de los dos CSV, normalización de códigos, lectura del
ZIP y el protocolo de descarga contra una sesión falsa. Nada toca la red ni la
BD (la carga de `load.py` es SQL y no se prueba aquí).

**De dónde salen las filas.** El ZIP real ya no se puede bajar sin pasar un
reCAPTCHA (ver el docstring del módulo), así que el recorte no es un trozo del
fichero: las filas están reconstruidas desde `geo.entidad_poblacion` y
`geo.municipio` de la BD de desarrollo, que se cargó con la vintage 2026-03.
Códigos, nombres, tipos, poblaciones y coordenadas son los reales; las columnas
que la tabla no guarda (`HOJA_MTN25`, `ORIGENCOOR`, `SUPERFICIE`, `ID_REL`, los flags…)
llevan relleno. Las cabeceras son las del nomenclátor del IGN.

Lo que se fija son trampas que fallan EN SILENCIO —no lanzan, cargan un dato
equivocado—: el tipo que no se deduce del código, la capital que no es
`…000101`, el `COD_INE` de 11 dígitos, la coma decimal (también en la altitud),
el orden lon/lat y la respuesta 200 del CNIG que no es un ZIP.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.sources import ign_nomenclator as ngmep
from datamaps_ingest.worker import COMANDOS

CABECERA_ENTIDADES = (
    "CODIGOINE;NOMBRE;COD_PROV;PROVINCIA;TIPO;POBLACION;INEMUNI;HOJA_MTN25;"
    "LONGITUD_ETRS89_REGCAN95;LATITUD_ETRS89_REGCAN95;ORIGENCOOR;ALTITUD;"
    "ORIGENALTITUD;SUPRIMIDA_INE;DISCREPANTE_INE"
)

# Una fila de cada uno de los seis TIPO, más las que rompen algo:
#   08008000200  «Capital de municipio» con núcleo 00 (el layout diría «singular»)
#   37185000002  «Entidad singular» con núcleo ≠ 00 (el layout diría «núcleo»)
#   46250000101  Benifaraig: NO es la capital de València aunque acabe en 000101
#   22163000102  altitud con decimales
#   38013000000  El Hierro: el extremo oeste de la envolvente (lon −18)
#   03014000199  SINTÉTICA: carácter de la franja 0x80-0x9F de cp1252 (’), celdas
#                vacías y SUPRIMIDA_INE = VERDADERO
ENTIDADES_CSV = "\r\n".join([
    CABECERA_ENTIDADES,
    "01001000000;Alegría-Dulantzi;01;Araba/Álava;Municipio;2961;01001;0113-3;"
    "-2,512507724;42,84045247;Mapa;568;MDT5;FALSO;FALSO",
    "01001000100;Alegría-Dulantzi;01;Araba/Álava;Entidad singular;2842;01001;0113-3;"
    "-2,51243731;42,83981158;Mapa;568;MDT5;FALSO;FALSO",
    "01001000101;Alegría-Dulantzi;01;Araba/Álava;Capital de municipio;2842;01001;0113-3;"
    "-2,512507724;42,84045247;Mapa;568;MDT5;FALSO;FALSO",
    "01001000199;Alegría-Dulantzi;01;Araba/Álava;Diseminado;0;01001;0113-3;"
    "-2,51243731;42,83981158;Mapa;568;MDT5;FALSO;FALSO",
    "01001000201;Egileta;01;Araba/Álava;Otras entidades;119;01001;0138-1;"
    "-2,535543764;42,8101189;Mapa;629;MDT5;FALSO;FALSO",
    "01037010000;Cicujano/Zekuiano;01;Araba/Álava;Entidad colectiva;100;01037;0138-2;"
    "-2,4391867;42,75347404;Mapa;679;MDT5;FALSO;VERDADERO",
    "03014000199;L’Alacantí;03;Alacant/Alicante;Diseminado;;03014;0872-1;"
    "-0,4814900;38,3452000;Mapa;;;VERDADERO;FALSO",
    "08008000200;Argençola;08;Barcelona;Capital de municipio;91;08008;0390-4;"
    "1,44366775;41,59861028;Mapa;733;MDT5;FALSO;FALSO",
    "20069000000;Donostia/San Sebastián;20;Gipuzkoa;Municipio;189507;20069;0064-2;"
    "-1,985720943;43,32152279;Mapa;6;MDT5;FALSO;FALSO",
    "20069000501;Donostia/San Sebastián;20;Gipuzkoa;Capital de municipio;184973;20069;0064-2;"
    "-1,985720943;43,32152279;Mapa;6;MDT5;FALSO;FALSO",
    "22163000102;Urbanización Parque de Guara;22;Huesca;Otras entidades;282;22163;0248-4;"
    "-0,448858068;42,26081332;Mapa;717,09381;MDT5;FALSO;FALSO",
    "37185000002;Mozodiel de Sanchíñigo;37;Salamanca;Entidad singular;26;37185;0452-4;"
    "-5,7120758;41,02668763;Mapa;780;MDT5;FALSO;FALSO",
    "38013000000;Frontera;38;Santa Cruz de Tenerife;Municipio;4648;38013;1105-3;"
    "-18,0109391;27,75353862;Mapa;255;MDT5;FALSO;FALSO",
    "46250000000;València;46;València/Valencia;Municipio;841558;46250;0722-2;"
    "-0,37739329;39,46990124;Mapa;16;MDT5;FALSO;FALSO",
    "46250000101;Benifaraig;46;València/Valencia;Otras entidades;969;46250;0696-4;"
    "-0,38563901;39,52939678;Mapa;22;MDT5;FALSO;FALSO",
    "46250001401;València;46;València/Valencia;Capital de municipio;799829;46250;0722-2;"
    "-0,37739329;39,46990124;Mapa;16;MDT5;FALSO;FALSO",
    "",
]).encode("cp1252")

CABECERA_MUNICIPIOS = (
    "COD_INE;ID_REL;COD_GEO;COD_PROV;PROVINCIA;NOMBRE_ACTUAL;POBLACION_MUNI;SUPERFICIE;"
    "PERIMETRO;COD_INE_CAPITAL;CAPITAL;POBLACION_CAPITAL;HOJA_MTN25;"
    "LONGITUD_ETRS89_REGCAN95;LATITUD_ETRS89_REGCAN95;ORIGENCOOR;ALTITUD;ORIGENALTITUD"
)

# `COD_INE` trae 11 dígitos. `15071` es el municipio que las Líneas Límite
# llaman «O Porto do Son» y el Nomenclátor «Porto do Son».
MUNICIPIOS_CSV = "\r\n".join([
    CABECERA_MUNICIPIOS,
    "01001000000;1010014;1010;01;Araba/Álava;Alegría-Dulantzi;2961;1994,5872;35015;"
    "01001000101;Alegría-Dulantzi;2842;0113-3;-2,512507724;42,84045247;Mapa;568;MDT5",
    "15071000000;1150713;15710;15;A Coruña;Porto do Son;9059;9458,03;64211;"
    "15071081101;Porto do Son;1874;0119-4;-9,00514;42,72503;Mapa;12;MDT5",
    "20069000000;1200697;20690;20;Gipuzkoa;Donostia/San Sebastián;189507;6105,71;60342;"
    "20069000501;Donostia/San Sebastián;184973;0064-2;-1,985720943;43,32152279;Mapa;6;MDT5",
    "46250000000;1462508;46250;46;València/Valencia;València;841558;13948,24;118712;"
    "46250001401;València;799829;0722-2;-0,37739329;39,46990124;Mapa;16;MDT5",
    "",
]).encode("cp1252")


def _zip(entradas: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre, contenido in entradas.items():
            zf.writestr(nombre, contenido)
    return buf.getvalue()


ZIP_NGMEP = _zip({
    "202603_NGMEP.mdb": b"",
    "ENTIDADES.csv": ENTIDADES_CSV,
    "MUNICIPIOS.csv": MUNICIPIOS_CSV,
    "EATIMS.csv": b"CODIGOINE;NOMBRE;LATITUD_ETRS89_REGCAN95;LONGITUD_ETRS89_REGCAN95\r\n",
})


@pytest.fixture
def zip_path(tmp_path: Path) -> Path:
    path = tmp_path / ngmep.NOMBRE_ZIP
    path.write_bytes(ZIP_NGMEP)
    return path


@pytest.fixture
def entidades() -> dict[str, ngmep.Entidad]:
    return {e.codigo_ine: e for e in ngmep.parse_entidades(ENTIDADES_CSV)}


@pytest.fixture
def municipios() -> dict[str, ngmep.MunicipioNgmep]:
    return {m.codigo_ine: m for m in ngmep.parse_municipios(MUNICIPIOS_CSV)}


# ── ENTIDADES.csv ─────────────────────────────────────────────────────────────


def test_lee_todas_las_filas_y_conserva_los_codigos(entidades) -> None:
    assert len(entidades) == 16
    assert all(len(c) == 11 and c.isdigit() for c in entidades)


def test_lee_cp1252_y_coma_decimal(entidades) -> None:
    e = entidades["01001000000"]
    assert e.nombre == "Alegría-Dulantzi"
    assert e.lon == pytest.approx(-2.512507724)
    assert e.lat == pytest.approx(42.84045247)
    # La franja 0x80-0x9F es la que distingue cp1252 de latin-1: con latin-1 la
    # comilla tipográfica (0x92) sale como un carácter de control, sin error.
    assert entidades["03014000199"].nombre == "L’Alacantí"


def test_utf8_no_es_la_codificacion(entidades) -> None:
    """El fichero NO es utf-8: decodificarlo así peta. Fija que el recorte ejerce
    de verdad la codificación y no pasa por casualidad con ASCII."""
    with pytest.raises(UnicodeDecodeError):
        ENTIDADES_CSV.decode("utf-8")


def test_tipo_se_copia_no_se_deduce(entidades) -> None:
    # Núcleo 00 → por el layout sería una entidad singular. Es una capital.
    assert entidades["08008000200"].tipo == "Capital de municipio"
    # Núcleo ≠ 00 → por el layout sería un núcleo. Es una entidad singular.
    assert entidades["37185000002"].tipo == "Entidad singular"
    # Acaba en 000101 como «la capital»… y es Benifaraig.
    assert entidades["46250000101"].tipo == "Otras entidades"
    assert entidades["46250000101"].nombre == "Benifaraig"


def test_los_seis_tipos_llegan_con_su_literal(entidades) -> None:
    assert {e.tipo for e in entidades.values()} == {
        "Municipio", "Capital de municipio", "Entidad singular",
        "Entidad colectiva", "Diseminado", "Otras entidades",
    }
    assert ngmep.TIPO_MUNICIPIO in {e.tipo for e in entidades.values()}


def test_codigo_entidad_empieza_por_el_del_municipio(entidades) -> None:
    assert all(e.codigo_ine[:5] == e.codigo_municipio for e in entidades.values())
    assert all(len(e.codigo_municipio) == 5 for e in entidades.values())


def test_lon_lat_no_se_intercambian(entidades) -> None:
    # La envolvente de España (con Canarias). Con lon/lat al revés caen TODAS fuera.
    for e in entidades.values():
        assert -18.5 <= e.lon <= 4.5, e
        assert 27.0 <= e.lat <= 44.0, e
    assert entidades["38013000000"].lon == pytest.approx(-18.0109391)  # El Hierro


def test_las_coordenadas_se_leen_por_nombre_de_columna() -> None:
    """EATIMS.csv trae `LATITUD;LONGITUD`, al revés que ENTIDADES. Si un día
    ENTIDADES cambia el orden, leer por posición las intercambiaría en silencio."""
    al_reves = (
        "CODIGOINE;NOMBRE;TIPO;POBLACION;INEMUNI;"
        "LATITUD_ETRS89_REGCAN95;LONGITUD_ETRS89_REGCAN95;ALTITUD\r\n"
        "28079000101;Madrid;Capital de municipio;3332035;28079;40,4165;-3,70256;657\r\n"
    ).encode("cp1252")
    (e,) = ngmep.parse_entidades(al_reves)
    assert (e.lon, e.lat) == (pytest.approx(-3.70256), pytest.approx(40.4165))


def test_coordenadas_fuera_de_rango_lanzan() -> None:
    mal = (
        "CODIGOINE;NOMBRE;TIPO;POBLACION;INEMUNI;LONGITUD_X;LATITUD_X\r\n"
        "28079000101;Madrid;Capital de municipio;1;28079;-3,7;404165\r\n"
    ).encode("cp1252")
    with pytest.raises(ValueError, match="fuera de rango"):
        ngmep.parse_entidades(mal)


def test_poblacion_cero_es_un_dato_y_vacio_es_un_hueco(entidades) -> None:
    assert entidades["01001000199"].poblacion == 0       # diseminado sin habitantes
    assert entidades["03014000199"].poblacion is None    # celda vacía
    assert entidades["03014000199"].altitud_m is None


def test_altitud_con_decimales_se_redondea_no_se_pega(entidades) -> None:
    """`717,09381` son 717 m. Quitar la coma da 71.709.381, que es lo que dejó en
    la BD la carga del 2026-09-13 en 1.307 filas."""
    assert entidades["22163000102"].altitud_m == 717
    assert entidades["01001000201"].altitud_m == 629


def test_flags_verdadero_falso_se_leen_como_bool(entidades) -> None:
    assert entidades["03014000199"].suprimida_ine is True
    assert entidades["03014000199"].discrepante_ine is False
    assert entidades["01037010000"].discrepante_ine is True
    assert entidades["01001000100"].suprimida_ine is False


def test_falta_una_columna_obligatoria() -> None:
    sin_tipo = b"CODIGOINE;NOMBRE;POBLACION;INEMUNI;LONGITUD_X;LATITUD_X\r\n"
    with pytest.raises(ValueError, match="TIPO"):
        ngmep.parse_entidades(sin_tipo)


def test_las_lineas_en_blanco_no_son_entidades() -> None:
    con_blancos = ENTIDADES_CSV + b"\r\n;;;;;;;;;;;;;;\r\n"
    assert len(ngmep.parse_entidades(con_blancos)) == 16


# ── MUNICIPIOS.csv ────────────────────────────────────────────────────────────


def test_cod_ine_de_municipio_trae_11_digitos_y_se_trunca(municipios) -> None:
    """Sin truncar, ninguno casa con `geo.municipio.codigo_ine` (5 dígitos) y la
    población y la capital no se escriben en ningún municipio."""
    assert set(municipios) == {"01001", "15071", "20069", "46250"}


def test_capital_sale_de_cod_ine_capital(municipios) -> None:
    assert municipios["46250"].codigo_capital == "46250001401"   # no 46250000101
    assert municipios["20069"].codigo_capital == "20069000501"
    assert municipios["01001"].codigo_capital == "01001000101"   # aquí sí coincide


def test_la_capital_resuelve_contra_una_entidad_de_tipo_capital(entidades, municipios) -> None:
    for cod in ("01001", "20069", "46250"):
        capital = entidades[municipios[cod].codigo_capital]
        assert capital.tipo == ngmep.TIPO_CAPITAL
        assert capital.codigo_municipio == cod


def test_poblacion_y_superficie_del_municipio(municipios) -> None:
    m = municipios["46250"]
    assert m.poblacion == 841558
    assert m.superficie_ha == pytest.approx(13948.24)   # coma decimal
    assert m.altitud_m == 16
    # El nombre se lee, pero es informativo: la carga no lo escribe.
    assert municipios["15071"].nombre == "Porto do Son"


# ── Normalización de celdas ───────────────────────────────────────────────────


@pytest.mark.parametrize(("crudo", "esperado"), [
    ("01001000100", "01001000100"),
    ("1001000100", "01001000100"),      # perdió el cero al pasar por una hoja de cálculo
    (" 46250001401 ", "46250001401"),
])
def test_codigo_entidad(crudo: str, esperado: str) -> None:
    assert ngmep.codigo_entidad(crudo) == esperado


@pytest.mark.parametrize("crudo", ["", "0100100010A", "010010001000", "01001-000100"])
def test_codigo_entidad_invalido(crudo: str) -> None:
    with pytest.raises(ValueError):
        ngmep.codigo_entidad(crudo)


@pytest.mark.parametrize(("crudo", "esperado"), [
    ("01001", "01001"),
    ("1001", "01001"),                  # INEMUNI sin su cero
    ("46250000000", "46250"),           # COD_INE de MUNICIPIOS.csv
    ("1001000000", "01001"),            # el mismo, sin su cero
    ("52001000000", "52001"),
])
def test_codigo_municipio(crudo: str, esperado: str) -> None:
    assert ngmep.codigo_municipio(crudo) == esperado


@pytest.mark.parametrize("crudo", ["", "4625A", "462500000000"])
def test_codigo_municipio_invalido(crudo: str) -> None:
    with pytest.raises(ValueError):
        ngmep.codigo_municipio(crudo)


def test_decimal_entero_y_booleano() -> None:
    assert ngmep.decimal("-2,512507724") == pytest.approx(-2.512507724)
    assert ngmep.decimal("  ") is None
    assert ngmep.entero("2842") == 2842
    assert ngmep.entero("2842,0") == 2842
    assert ngmep.entero("") is None
    with pytest.raises(ValueError):
        ngmep.entero("12,5")            # una población con decimales es otra columna
    assert ngmep.altitud("1,5") == 2
    assert ngmep.altitud("-3,2") == -3
    assert ngmep.booleano("verdadero") is True
    assert ngmep.booleano("") is False
    with pytest.raises(ValueError):
        ngmep.booleano("1")             # no es 0/1: si cambia el formato, que se vea


# ── El ZIP ────────────────────────────────────────────────────────────────────


def test_vintage_sale_del_nombre_del_mdb(zip_path: Path) -> None:
    assert ngmep.vintage(zip_path) == "2026-03"


def test_vintage_sin_mdb_falla(tmp_path: Path) -> None:
    path = tmp_path / "sin_mdb.zip"
    path.write_bytes(_zip({"ENTIDADES.csv": ENTIDADES_CSV}))
    with pytest.raises(RuntimeError, match="NGMEP.mdb"):
        ngmep.vintage(path)


def test_lee_los_dos_csv_del_zip(zip_path: Path) -> None:
    assert len(ngmep.leer_entidades(zip_path)) == 16
    assert len(ngmep.leer_municipios(zip_path)) == 4


def test_lee_el_csv_aunque_venga_en_una_carpeta(tmp_path: Path) -> None:
    path = tmp_path / "con_carpeta.zip"
    path.write_bytes(_zip({"BD_Municipios-Entidades/entidades.csv": ENTIDADES_CSV}))
    assert len(ngmep.leer_entidades(path)) == 16


def test_zip_sin_entidades_lo_dice(tmp_path: Path) -> None:
    path = tmp_path / "vacio.zip"
    path.write_bytes(_zip({"202603_NGMEP.mdb": b""}))
    with pytest.raises(ValueError, match="ENTIDADES.csv"):
        ngmep.leer_entidades(path)


# ── La descarga, contra una sesión falsa ──────────────────────────────────────

HTML_ARCHIVOS = (
    '<a id="linkDescDir_9000123" class="cursorPointer" title="Descargar"></a>'
    '<a id="linkDescDirMov_9000123" title="Descargar"></a>'
)
HTML_NO_AUTORIZADO = (
    "<html><body>Error en el protocolo de descarga. No está autorizado.</body></html>"
).encode()


class _SesionFalsa:
    """Responde a `post` por URL y apunta lo que se le pidió."""

    def __init__(self, respuestas: dict[str, bytes | Exception]) -> None:
        self.respuestas = respuestas
        self.peticiones: list[tuple[str, dict]] = []

    def post(self, url: str, *, data: dict | None = None) -> PoliteResponse:
        self.peticiones.append((url, data or {}))
        r = self.respuestas[url]
        if isinstance(r, Exception):
            raise r
        return PoliteResponse(url=url, status=200, content=r, headers={})


def test_descubre_el_secuencial_en_el_html() -> None:
    s = _SesionFalsa({ngmep.URL_ARCHIVOS: HTML_ARCHIVOS.encode()})
    assert ngmep.descubrir_secuencial(s) == "9000123"
    assert s.peticiones == [
        (ngmep.URL_ARCHIVOS, {"codSerie": "NGMEN", "codAgr": "EGRNA", "numPagina": "1"})
    ]


def test_secuencial_de_respaldo_si_el_html_no_lo_trae(capsys) -> None:
    s = _SesionFalsa({ngmep.URL_ARCHIVOS: b"<html>sin enlaces</html>"})
    assert ngmep.descubrir_secuencial(s) == ngmep.SECUENCIAL_RESPALDO
    assert "respaldo" in capsys.readouterr().err   # avisa: no es un fallo mudo


def test_secuencial_de_respaldo_si_la_peticion_falla(capsys) -> None:
    s = _SesionFalsa({ngmep.URL_ARCHIVOS: ConnectionError("caído")})
    assert ngmep.descubrir_secuencial(s) == ngmep.SECUENCIAL_RESPALDO
    assert "respaldo" in capsys.readouterr().err


def test_descarga_con_el_secuencial_descubierto_y_cachea(tmp_path: Path) -> None:
    s = _SesionFalsa({
        ngmep.URL_ARCHIVOS: HTML_ARCHIVOS.encode(),
        ngmep.URL_DESCARGA: ZIP_NGMEP,
    })
    path, resp = ngmep.descargar(tmp_path / "cache", s)
    assert s.peticiones[-1] == (ngmep.URL_DESCARGA, {"secDescDirLA": "9000123"})
    assert path.name == ngmep.NOMBRE_ZIP
    assert path.read_bytes() == ZIP_NGMEP == resp.content
    assert ngmep.vintage(path) == "2026-03"


def test_un_200_que_no_es_un_zip_no_se_da_por_bueno(tmp_path: Path) -> None:
    """Lo que el CNIG responde desde que puso el reCAPTCHA: 200 y una página HTML.
    Ni se cachea ni se parsea: se dice qué hacer."""
    s = _SesionFalsa({
        ngmep.URL_ARCHIVOS: HTML_ARCHIVOS.encode(),
        ngmep.URL_DESCARGA: HTML_NO_AUTORIZADO,
    })
    with pytest.raises(ngmep.DescargaNoAutorizadaError, match="--zip"):
        ngmep.descargar(tmp_path / "cache", s)
    assert not (tmp_path / "cache" / ngmep.NOMBRE_ZIP).exists()


def test_es_zip() -> None:
    assert ngmep.es_zip(ZIP_NGMEP)
    assert not ngmep.es_zip(HTML_NO_AUTORIZADO)
    assert not ngmep.es_zip(b"")


# ── El comando ────────────────────────────────────────────────────────────────


def test_el_comando_esta_en_la_lista_blanca_y_en_el_cli() -> None:
    from datamaps_ingest.cli import main

    assert COMANDOS["ingest-nomenclator"].subcomando == "ingest-nomenclator"
    assert COMANDOS["ingest-nomenclator"].params == {}
    assert "ingest-nomenclator" in main.commands
    # `--zip` es de terminal: la cola no lo ofrece.
    assert [p.name for p in main.commands["ingest-nomenclator"].params] == ["zip_local"]
