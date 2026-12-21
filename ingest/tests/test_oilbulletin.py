from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

import pytest

from datamaps_ingest.indicadores import SOURCES, OilBulletinSource
from datamaps_ingest.pipeline import CatalogEntry
from datamaps_ingest.sources import oilbulletin

CTX = {"ES": "ESP", "GR": "GRC", "GB": "GBR", "AT": "AUT"}


def _col(i: int) -> str:
    return chr(ord("A") + i)


def _xlsx(hojas: dict[str, list[list[str | None]]]) -> bytes:
    """Libro mínimo con celdas `inlineStr` (lo que lee `xlsx.leer_hoja`)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(
                f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(hojas, 1)
            )
            + "</sheets></workbook>",
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(
                f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>'
                for i in range(1, len(hojas) + 1)
            )
            + "</Relationships>",
        )
        for i, filas in enumerate(hojas.values(), 1):
            xml = ""
            for r, fila in enumerate(filas, 1):
                xml += f'<row r="{r}">' + "".join(
                    f'<c r="{_col(c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
                    for c, v in enumerate(fila) if v is not None
                ) + "</row>"
            z.writestr(
                f"xl/worksheets/sheet{i}.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{xml}</sheetData></worksheet>",
            )
    return buf.getvalue()


def _hoja(infijo: str, escala: float = 1.0) -> list[list[str | None]]:
    # Bloques de ancho distinto: EUR (agregado), AT con 2 productos, GR con 3 y UK con 1.
    cab = ["Titulo", "CTR",
           f"EU_{infijo}_euro95", "CTR",
           f"EUR_{infijo}_euro95", "CTR",
           f"AT_{infijo}_euro95", f"AT_{infijo}_diesel", "CTR",
           f"GR_{infijo}_euro95", f"GR_{infijo}_diesel", f"GR_{infijo}_heating_oil", "CTR",
           f"UK_{infijo}_diesel", "UK_exchange_rate"]
    return [
        cab,
        [None] * len(cab),
        ["Date"] + [None] * (len(cab) - 1),
        # 46300 = 2026-10-05, 46293 = 2026-09-28 (lunes); AT sin diésel el 28/09, UK solo diésel
        ["46300", "EU_", "1", "EUR_", "2", "AT_", str(1800 * escala), str(2100 * escala), "GR_",
         str(1900 * escala), str(1700 * escala), str(1000 * escala), "UK_",
         str(2000 * escala), "0.86"],
        ["46293", "EU_", "1", "EUR_", "2", "AT_", str(1790 * escala), None, "GR_",
         str(1890 * escala), None, str(990 * escala), "UK_", None, "0.86"],
        [None, "Disclaimer"],
    ]


LIBRO = _xlsx({
    "Prices with taxes": _hoja("price_with_tax"),
    "Prices wo taxes": _hoja("price_wo_tax", 0.5),
    "Consumption": [["x"]],
})


def _entry(serie_externa: str) -> CatalogEntry:
    return CatalogEntry(
        source_id="ec_weekly_oil_bulletin", serie_externa=serie_externa,
        indicador="precio_carburante", nombre="Precio", periodicidad="semanal",
        unidad="€ por 1.000 l",
    )


def test_columnas_por_cabecera_en_bloques_de_ancho_distinto() -> None:
    gas = {s.codigo_ine: s for s in oilbulletin.parse_datos(LIBRO, "with_tax:euro95")}
    # Sin los agregados EU/EUR ni UK (sin gasolina); EL/GR → GR.
    assert set(gas) == {"AT", "GR"}
    assert [d.valor for d in gas["GR"].datos] == [1890.0, 1900.0]
    assert [d.valor for d in gas["AT"].datos] == [1790.0, 1800.0]
    diesel = {s.codigo_ine: s for s in oilbulletin.parse_datos(LIBRO, "with_tax:diesel")}
    assert set(diesel) == {"AT", "GR", "GB"}  # UK → GB (ISO-2)
    assert [d.valor for d in diesel["AT"].datos] == [2100.0]  # la celda vacía no es dato
    assert [d.valor for d in diesel["GB"].datos] == [2000.0]


def test_periodo_semanal_es_el_lunes() -> None:
    s = oilbulletin.parse_datos(LIBRO, "with_tax:euro95")[0]
    d = s.datos[-1]
    assert (d.periodo, d.periodo_codigo, d.anyo) == ("2026-10-05", "W", 2026)
    assert d.fecha.isoformat() == "2026-10-05" and d.fecha.weekday() == 0
    assert s.datos[0].periodo == "2026-09-28"


def test_hoja_sin_impuestos_y_producto() -> None:
    s = {x.codigo_ine: x for x in oilbulletin.parse_datos(LIBRO, "wo_tax:heating_oil")}
    assert set(s) == {"GR"} and s["GR"].datos[-1].valor == 500.0


def test_serie_externa_invalida() -> None:
    with pytest.raises(ValueError):
        oilbulletin.dividir_serie_externa("with_tax:lpg")
    sin_cabeceras = _xlsx({"Prices with taxes": [["Titulo"]], "Prices wo taxes": [["x"]]})
    with pytest.raises(RuntimeError):
        oilbulletin.parse_datos(sin_cabeceras, "with_tax:diesel")


def test_catalogo_tiene_las_seis_rebanadas() -> None:
    assert set(oilbulletin.HOJAS) == {"with_tax", "wo_tax"} and len(oilbulletin.PRODUCTOS) == 3


def test_admitir_traduce_a_iso3_y_filtra() -> None:
    src = OilBulletinSource()
    series = {s.codigo_ine: s for s in oilbulletin.parse_datos(LIBRO, "with_tax:diesel")}
    gb = series["GB"]
    assert src.admitir(gb, _entry("with_tax:diesel"), CTX).decision == "publicar"
    assert gb.codigo_ine == "GBR"
    assert src.admitir(series["AT"], _entry("with_tax:diesel"), {}).decision == "filtrar"


def test_registrada() -> None:
    assert SOURCES["ec_weekly_oil_bulletin"].source_id == "ec_weekly_oil_bulletin"
