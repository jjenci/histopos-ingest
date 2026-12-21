"""Tests de la fuente Maddison Project Database (GGDC).

No hay fixture binario: los .xlsx de prueba se CONSTRUYEN aquí con `zipfile`, que
es lo que permite fabricar a mano los casos que un fichero real no deja provocar
—una celda omitida, una cabecera cambiada, una descarga truncada— y que son
justamente los que rompen en silencio.

Las cifras de España que aparecen abajo son las del fichero real `mpd2023_web.xlsx`
(comprobadas el 2026-08-19), para que el test falle si el parser deja de leer lo
que el proveedor publica.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import maddison, xlsx

CABECERA = list(maddison.COLUMNAS)

# Filas de ejemplo con los cuatro casos que importan: país con las dos variables,
# país solo con población, hueco (fila del producto cartesiano sin ningún dato) y
# estado histórico que no tiene frontera en `world.country`.
FILAS = [
    ["ESP", "Spain", "Western Europe", "1850", "1702.9349264460188", "14894"],
    ["ESP", "Spain", "Western Europe", "1900", "2672.3905281378852", "18566"],
    ["ESP", "Spain", "Western Europe", "2022", "34123.386709528146", "47625.4"],
    ["AFG", "Afghanistan", "South and South East Asia", "1", None, None],
    ["AFG", "Afghanistan", "South and South East Asia", "1820", None, "3280"],
    ["SUN", "Former USSR", "Eastern Europe", "1885", "1256", "116000"],
]


def _hoja_xml(filas: list[list[str | None]], *, omitir: tuple[int, int] | None = None) -> str:
    """Hoja en XML. `omitir=(fila, col)` borra la celda ENTERA, como hace Excel."""
    letras = "ABCDEF"
    out = ['<sheetData>']
    for i, fila in enumerate(filas, start=1):
        out.append(f'<row r="{i}">')
        for j, valor in enumerate(fila):
            if omitir == (i, j) or valor is None:
                continue
            ref = f"{letras[j]}{i}"
            try:
                float(valor)
                out.append(f'<c r="{ref}"><v>{valor}</v></c>')
            except ValueError:
                out.append(f'<c r="{ref}" t="inlineStr"><is><t>{valor}</t></is></c>')
        out.append("</row>")
    out.append("</sheetData>")
    return (
        '<?xml version="1.0"?><worksheet '
        'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(out)
        + "</worksheet>"
    )


def _xlsx(filas: list[list[str | None]], *, hoja: str = maddison.HOJA, **kw) -> bytes:
    """Un .xlsx mínimo con dos hojas, para que resolver el nombre importe."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0"?><workbook '
            'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Notes" sheetId="1" r:id="rId1"/>'
            f'<sheet name="{hoja}" sheetId="2" r:id="rId2"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0"?><Relationships '
            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>',
        )
        z.writestr("xl/worksheets/sheet1.xml", _hoja_xml([["Maddison Project Database"]]))
        z.writestr("xl/worksheets/sheet2.xml", _hoja_xml([CABECERA, *filas], **kw))
    return buf.getvalue()


def _ficha(content: bytes, **kw) -> dict:
    ficha = {
        "id": 421302,
        "nombre": maddison.FICHERO,
        "bytes": len(content),
        "checksum_tipo": "SHA-1",
        "checksum": hashlib.sha1(content).hexdigest(),  # noqa: S324
        "publicado": "2024-04-26T08:43:37Z",
        "version": "1.0",
    }
    ficha.update(kw)
    return ficha


class SessionDeFichero:
    """Doble de `PoliteSession`: sirve los metadatos del dataset y el fichero."""

    def __init__(self, content: bytes, *, ficha: dict | None = None) -> None:
        self.content = content
        self.ficha = ficha or _ficha(content)
        self.urls: list[str] = []

    def get(self, url: str, *, params: dict | None = None) -> PoliteResponse:
        self.urls.append(url)
        if "/api/datasets/" in url:
            cuerpo = {
                "data": {
                    "latestVersion": {
                        "versionNumber": 1,
                        "versionMinorNumber": 0,
                        "releaseTime": self.ficha["publicado"],
                        "files": [
                            {"dataFile": {"id": 421303, "filename": "maddison2023_web.dta",
                                          "filesize": 10, "checksum": {}}},
                            {"dataFile": {
                                "id": self.ficha["id"], "filename": self.ficha["nombre"],
                                "filesize": self.ficha["bytes"],
                                "checksum": {"type": self.ficha["checksum_tipo"],
                                             "value": self.ficha["checksum"]},
                            }},
                        ],
                    }
                }
            }
            return PoliteResponse(url, 200, json.dumps(cuerpo).encode("utf-8"), {})
        return PoliteResponse(url, 200, self.content, {"content-type": "application/vnd.ms-excel"})


# ── Lectura del .xlsx ─────────────────────────────────────────────────────────


def test_lee_la_hoja_por_nombre_y_no_por_orden() -> None:
    filas = xlsx.leer_hoja(_xlsx(FILAS), nombre=maddison.HOJA)
    assert filas[0] == CABECERA
    assert filas[1][:4] == ["ESP", "Spain", "Western Europe", "1850"]


def test_hoja_inexistente_falla_diciendo_cuales_hay() -> None:
    with pytest.raises(RuntimeError, match="Notes"):
        xlsx.leer_hoja(_xlsx(FILAS), nombre="Regional data")


def test_una_celda_omitida_no_corre_las_columnas() -> None:
    """Excel OMITE las celdas vacías: el `gdppc` que falta no puede volverse `pop`.

    Es el fallo silencioso de esta fuente: sin indexar por la referencia de celda,
    la población de 1820 de Afganistán se publicaría como PIB per cápita.
    """
    # Fila 6 de la hoja (cabecera + 4ª fila de datos), columna E (gdppc).
    content = _xlsx(FILAS, omitir=(6, 4))
    filas = xlsx.leer_hoja(content, nombre=maddison.HOJA)
    afg = [f for f in filas if f[0] == "AFG" and f[3] == "1820"][0]
    assert afg[4] is None
    assert afg[5] == "3280"


def test_indice_de_columna_pasa_de_la_z() -> None:
    assert xlsx.indice_columna("A1") == 0
    assert xlsx.indice_columna("F131145") == 5
    assert xlsx.indice_columna("AA7") == 26


# ── Captura ───────────────────────────────────────────────────────────────────


def test_fetch_localiza_el_fichero_por_doi_y_transcribe_la_hoja() -> None:
    ses = SessionDeFichero(_xlsx(FILAS))
    url, resp, payload = maddison.fetch_full_data(ses)  # type: ignore[arg-type]

    assert ses.urls[0].endswith(maddison.DOI)          # 1º los metadatos, por DOI
    assert url == maddison.fichero_url(421302)         # 2º el fichero, por id
    assert payload["columnas"] == CABECERA
    assert len(payload["filas"]) == len(FILAS)
    assert payload["fichero"]["nombre"] == maddison.FICHERO
    # El sha256 del .xlsx viaja en el blob: el snapshot es JSON, pero el fichero
    # original sigue siendo verificable desde él.
    assert payload["fichero"]["sha256"] == hashlib.sha256(ses.content).hexdigest()
    assert resp.content == json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def test_el_blob_es_estable_byte_a_byte() -> None:
    """Dos capturas del mismo fichero = mismo hash = mismo snapshot (idempotencia)."""
    content = _xlsx(FILAS)
    a = maddison.fetch_full_data(SessionDeFichero(content))[1].content  # type: ignore[arg-type]
    b = maddison.fetch_full_data(SessionDeFichero(content))[1].content  # type: ignore[arg-type]
    assert a == b


def test_descarga_truncada_no_se_publica() -> None:
    content = _xlsx(FILAS)
    ses = SessionDeFichero(content, ficha=_ficha(content, bytes=len(content) + 10))
    with pytest.raises(RuntimeError, match="Captura incompleta"):
        maddison.fetch_full_data(ses)  # type: ignore[arg-type]


def test_checksum_que_no_casa_no_se_publica() -> None:
    content = _xlsx(FILAS)
    ses = SessionDeFichero(content, ficha=_ficha(content, checksum="0" * 40))
    with pytest.raises(RuntimeError, match="SHA-1"):
        maddison.fetch_full_data(ses)  # type: ignore[arg-type]


def test_fichero_que_no_esta_en_el_dataset_falla() -> None:
    ses = SessionDeFichero(_xlsx(FILAS))
    with pytest.raises(RuntimeError, match="no publica"):
        maddison.fetch_full_data(ses, fichero="mpd2030_web.xlsx")  # type: ignore[arg-type]


def test_cabecera_distinta_aborta_la_transcripcion() -> None:
    """Si el proveedor reordena columnas, publicar sería publicar otra cosa."""
    filas = xlsx.leer_hoja(_xlsx(FILAS), nombre=maddison.HOJA)
    filas[0] = ["countrycode", "country", "region", "year", "pop", "gdppc"]
    with pytest.raises(RuntimeError, match="cabecera"):
        maddison.transcribir(filas, _ficha(b""), doi=maddison.DOI, url="u")


# ── Parseo ────────────────────────────────────────────────────────────────────


def _payload() -> dict:
    return maddison.fetch_full_data(SessionDeFichero(_xlsx(FILAS)))[2]  # type: ignore[arg-type]


def test_parse_proyecta_la_columna_pedida() -> None:
    series = {s.cod: s for s in maddison.parse_variable(
        _payload(), "gdppc", nombre="PIB per cápita real (Maddison)", unidad="US$ de 2011 (PPA)"
    )}
    esp = series["gdppc.ESP"]
    assert esp.nivel == "pais" and esp.codigo_ine == "ESP"
    assert [d.anyo for d in esp.datos] == [1850, 1900, 2022]
    assert esp.datos[-1].valor == pytest.approx(34123.3867095)
    assert esp.datos[-1].periodo == "2022" and esp.datos[-1].periodo_codigo == "A"
    # Afganistán no tiene ningún PIB per cápita en el ejemplo: no hay serie vacía.
    assert "gdppc.AFG" not in series


def test_parse_no_confunde_hueco_con_cero() -> None:
    series = {s.cod: s for s in maddison.parse_variable(
        _payload(), "pop", nombre="Población", unidad="miles de personas"
    )}
    afg = series["pop.AFG"]
    assert [(d.anyo, d.valor) for d in afg.datos] == [(1820, 3280.0)]


def test_parse_deja_la_metadata_vacia() -> None:
    """La región del MPD NO es una variante del indicador (ver `parse_variable`)."""
    series = maddison.parse_variable(_payload(), "pop", nombre="n", unidad="u")
    assert all(s.metadata == {} for s in series)


def test_variable_desconocida_falla() -> None:
    with pytest.raises(ValueError, match="gdp_pc"):
        maddison.parse_variable(_payload(), "gdp_pc", nombre="n", unidad="u")


# ── Adaptador y catálogo ──────────────────────────────────────────────────────


def _entry(serie_externa: str) -> CatalogEntry:
    filas = {r.serie_externa: r for r in load_series_catalog(source_id="ggdc_mpd_2023")}
    return filas[serie_externa]


def test_el_catalogo_declara_las_dos_variables() -> None:
    gdppc, pop = _entry("gdppc"), _entry("pop")
    # Desde la 088 no tiene código propio: es una EXPRESIÓN de `pib` (per cápita,
    # PPA, precios constantes de 2011). `indicador_alias` traduce el viejo.
    assert gdppc.indicador == "pib"
    assert gdppc.dims == {
        "normalizacion": "per_capita",
        "conversion": "ppa",
        "precios": "constantes",
        "anyo_base": "2011",
        "moneda": "int$",
    }
    assert gdppc.factor_canonico == 1.0
    # El fichero da miles de personas y la unidad canónica del proyecto es personas.
    # Desde la 138 tampoco: es una EXPRESIÓN de `poblacion`, la estimación histórica.
    assert pop.indicador == "poblacion"
    assert pop.dims == {"normalizacion": "total", "metodo": "estimacion_historica"}
    assert pop.unidad_publicada == "personas"
    assert pop.factor_canonico == 1000.0


def test_no_compite_por_la_poblacion_a_secas() -> None:
    """Sin `metodo`, la serie caería en la expresión por defecto de `poblacion` y
    llevaría su eje de tiempo al año 1 (ver migraciones 047 y 138)."""
    catalogo = load_series_catalog(source_id="ggdc_mpd_2023")
    filas = [r for r in catalogo if r.indicador == "poblacion"]
    assert filas
    assert all(r.dims.get("metodo") == "estimacion_historica" for r in filas)


def test_admite_paises_con_frontera_y_filtra_estados_historicos() -> None:
    fuente = indicadores.MADDISON
    series = {s.cod: s for s in maddison.parse_variable(
        _payload(), "gdppc", nombre="n", unidad="u"
    )}
    ctx = {"ESP", "AFG"}   # lo que devolvería `world.country`: la URSS no está
    entry = _entry("gdppc")
    assert fuente.admitir(series["gdppc.ESP"], entry, ctx).decision == "publicar"
    filtrada = fuente.admitir(series["gdppc.SUN"], entry, ctx)
    assert filtrada.decision == "filtrar"
    assert "histórico" in filtrada.motivo


# ── Serie derivada: el PIB total que el MPD no publica ────────────────────────


def test_el_pib_derivado_es_el_producto_de_las_dos_columnas() -> None:
    series = {s.cod: s for s in maddison.parse_producto(
        _payload(), nombre="PIB real (Maddison, derivado)", unidad="miles de US$ de 2011 (PPA)"
    )}
    esp = series["gdp.ESP"]
    assert esp.nivel == "pais" and esp.codigo_ine == "ESP"
    # 2022: 34.123,386… US$/hab × 47.625,4 miles de hab = miles de US$.
    assert esp.datos[-1].anyo == 2022
    assert esp.datos[-1].valor == pytest.approx(34123.386709528146 * 47625.4)


def test_el_pib_derivado_solo_existe_donde_estan_los_dos_operandos() -> None:
    """Sin población no hay producto: rellenar el hueco sería inventar PIB."""
    series = {s.cod: s for s in maddison.parse_producto(
        _payload(), nombre="n", unidad="u"
    )}
    # AFG tiene población en 1820 pero ningún PIB per cápita en el ejemplo.
    assert "gdp.AFG" not in series
    # ESP tiene los dos en los tres años.
    assert [d.anyo for d in series["gdp.ESP"].datos] == [1850, 1900, 2022]


def test_la_serie_derivada_se_declara_como_tal() -> None:
    """Es lo que el pipeline lee para publicarla con `calculo='derivado'`."""
    serie = maddison.parse_producto(_payload(), nombre="n", unidad="u", factor=0.001)[0]
    assert serie.derivacion == {
        "operacion": "producto",
        "operandos": ["poblacion_historica", "pib_per_capita_ppa_2011"],
        "formula": "población histórica × PIB per cápita real",
        "factor": 0.001,
    }


def test_las_series_observadas_no_llevan_derivacion() -> None:
    """Si `parse_variable` la pusiera, el PIB per cápita del MPD —que sí lo publica
    el proveedor— aparecería en la ficha como calculado por nosotros."""
    series = maddison.parse_variable(_payload(), "gdppc", nombre="n", unidad="u")
    assert all(s.derivacion is None for s in series)


def test_el_adaptador_enruta_la_entrada_derivada() -> None:
    fuente = indicadores.MADDISON
    payload = _payload()
    derivadas = fuente.parse(payload, _entry("gdp"))
    observadas = fuente.parse(payload, _entry("gdppc"))
    assert all(s.cod.startswith("gdp.") for s in derivadas)
    assert all(s.derivacion for s in derivadas)
    assert all(s.cod.startswith("gdppc.") for s in observadas)


def test_el_catalogo_declara_la_conversion_a_millones() -> None:
    """El producto sale en miles de int$ porque la población viene en miles.

    La unidad dice `int$` y no `US$` desde la migración 086: el MPD rotula
    «US$ de 2011 (PPA)», pero la conversión ES por paridad de poder adquisitivo,
    así que la moneda es el dólar INTERNACIONAL —equivale al estadounidense solo
    por construcción y solo en EE.UU.—. El validador de la 084 rechaza la pareja
    `conversion=ppa` + `moneda=USD`, y hace bien.
    """
    gdp = _entry("gdp")
    assert gdp.indicador == "pib"
    assert gdp.dims["normalizacion"] == "total"
    assert gdp.factor_canonico == 0.001
    assert gdp.unidad_publicada == "M int$ de 2011"
    assert gdp.dims["conversion"] == "ppa"
    assert gdp.dims["anyo_base"] == "2011"


def test_la_fuente_esta_registrada_con_su_doi() -> None:
    fuente = indicadores.get_source("ggdc_mpd_2023")
    assert fuente is indicadores.MADDISON
    assert fuente.doi == maddison.DOI
    assert fuente.content_type == "application/json"  # el blob, no el .xlsx
