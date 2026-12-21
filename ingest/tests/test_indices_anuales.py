"""PNUD, ONU DESA, WIPO GII y Transparencia Internacional (migración 124)."""

from __future__ import annotations

import io
import zipfile

import pytest

from datamaps_ingest.indicadores import (
    SOURCES,
    TI_CPI,
    UNDESA_MIGRANT_STOCK,
    UNDP_HDR,
    WIPO_GII,
)
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import ti, undesa, undp, wipo, xlsx

# ── PNUD ──────────────────────────────────────────────────────────────────────

UNDP_CSV = (
    "iso3,country,hdi_2022,hdi_2023,hdi_f_2023,gii_rank_2023,gii_2023,co2_prod_2023,co2_prod_2022\n"
    "ESP,Spain,0.9,0.905,0.9,12,0.06,5.1,5.2\n"
    "AFG,Afghanistan,..,0.496,,181,,0.2,0.2\n"
    "ZZA.VHHD,Very high human development,0.9,0.91,0.9,,0.1,9,9\n"
)


def test_undp_recorta_co2_y_conserva_el_resto() -> None:
    texto = undp.recortar(UNDP_CSV)
    assert "co2_prod" not in texto
    assert texto.splitlines()[0] == (
        "iso3,country,hdi_2022,hdi_2023,hdi_f_2023,gii_rank_2023,gii_2023")


def test_undp_prefijo_exacto_y_huecos() -> None:
    texto = undp.recortar(UNDP_CSV)
    hdi = {s.codigo_ine: s for s in undp.parse_datos(texto, "hdi")}
    assert [(d.periodo, d.valor) for d in hdi["ESP"].datos] == [("2022", 0.9), ("2023", 0.905)]
    # '..' es hueco, no cero: AFG solo tiene 2023.
    assert [d.periodo for d in hdi["AFG"].datos] == ["2023"]
    # `hdi` no recoge `hdi_f_2023`, ni `gii` recoge `gii_rank_2023`.
    gii = undp.parse_datos(texto, "gii")
    assert {s.codigo_ine for s in gii} == {"ESP", "ZZA.VHHD"}
    assert gii[0].datos[0].valor == 0.06
    f = undp.parse_datos(texto, "hdi_f")
    assert {s.codigo_ine for s in f} == {"ESP", "ZZA.VHHD"}


def test_undp_prefijo_desconocido_falla() -> None:
    with pytest.raises(RuntimeError):
        undp.parse_datos(undp.recortar(UNDP_CSV), "nada")


# ── WIPO ──────────────────────────────────────────────────────────────────────

def _wipo_csv(n_index: int = 120, anyo: str = "2025") -> str:
    filas = ['"GIIYR","INDEX","CODE","ISO3","DATAYR","VALUE_SCREEN","VALUE_TREAT","SCORE","RANK"']
    filas.append(f'{anyo},1000,"AppCrea","ESP",2024,1.0,2.0,777.7,10')  # indicador: tercero
    for i in range(n_index):
        iso = f"{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}X"
        filas.append(f'{anyo},969,"Index","{iso}",NA,NA,NA,{40 + i / 10},{i + 1}')
    filas.append(f'{anyo},969,"Index","NOV",NA,NA,NA,NA,NA')
    return "\n".join(filas) + "\n"


def test_wipo_solo_filas_calculadas() -> None:
    texto = wipo.recortar(_wipo_csv())
    assert "AppCrea" not in texto and "777.7" not in texto
    series = wipo.parse_datos(texto, "Index", unidad="puntos")
    assert len(series) == 120                      # NOV (SCORE=NA) no es serie
    assert series[0].datos[0].periodo == "2025"
    assert all(s.nivel == "pais" for s in series)


def test_wipo_rechaza_edicion_distinta_o_captura_corta() -> None:
    with pytest.raises(RuntimeError, match="edición"):
        wipo.recortar(_wipo_csv(anyo="2026"))
    with pytest.raises(RuntimeError, match="incompleta"):
        wipo.recortar(_wipo_csv(n_index=10))


# ── Transparencia Internacional ───────────────────────────────────────────────

CPI_FILAS = [
    ["Corruption Perceptions Index 2025: Score timeseries since 2012"],
    [None],
    # El fichero real escribe «CPI Score» con mayúscula en 2012 y 2013.
    ["Country / Territory", "ISO3", "Region", "CPI score 2025", "Rank 2025", "CPI score 2024",
     "CPI Score 2012"],
    ["Denmark", "DNK", "WE/EU", "89", "1", "90", "90"],
    ["Somalia", "SOM", "SSA", "9", "182", None, "8"],
    ["Nota al pie", None, None, None],
]


def test_ti_transcribe_solo_puntuacion_y_parsea() -> None:
    doc = ti.transcribir(CPI_FILAS, url="u", sha256="h")
    assert doc["anyos"] == [2012, 2024, 2025]
    assert "Rank" not in str(doc["filas"])
    series = {s.codigo_ine: s for s in ti.parse_datos(doc)}
    assert set(series) == {"DNK", "SOM"}
    assert [(d.periodo, d.valor) for d in series["SOM"].datos] == [("2012", 8.0), ("2025", 9.0)]
    # Sin transformar: la fuente es CC BY-ND.
    assert series["DNK"].datos[-1].valor == 89.0


def test_ti_falla_si_cambia_la_forma() -> None:
    with pytest.raises(RuntimeError):
        ti.transcribir([["x", "y"]], url="u", sha256="h")


# ── ONU DESA ──────────────────────────────────────────────────────────────────

def _desa_filas(anyos: tuple[int, ...] = undesa.ANYOS) -> list[list[str | None]]:
    titulo = [None] * 29
    titulo[5], titulo[13], titulo[21] = (
        "International migrant stock at mid-year, both sexes combined",
        "International migrant stock at mid-year, males",
        "International migrant stock at mid-year, females",
    )
    cab: list[str | None] = [None, "Region, development group, country or area", "Coverage",
                            "Data type", "Location code"]
    cab += [str(a) for _ in range(3) for a in anyos]

    def fila(m49: str, nombre: str, base: float) -> list[str | None]:
        vals = [str(base + k) for k in range(8)] + [str(base / 2 + k) for k in range(8)] \
            + [str(base / 2 + k) for k in range(8)]
        return ["1", nombre, None, None, m49, *vals]

    return [[None] * 5, titulo, cab, fila("900", "World", 1e6), fila("724", "Spain", 100.0),
            fila("4", "Afghanistan", 10.0)]


def test_undesa_transcribe_con_m49_de_tres_cifras_y_bloques_por_sexo() -> None:
    doc = undesa.transcribir(_desa_filas(), url="u", sha256="h")
    assert [f[0] for f in doc["filas"]] == ["900", "724", "004"]
    esp = next(s for s in undesa.parse_datos(doc, "total") if s.codigo_ine == "724")
    assert (esp.datos[0].periodo, esp.datos[0].valor) == ("1990", 100.0)
    assert (esp.datos[-1].periodo, esp.datos[-1].valor) == ("2024", 107.0)
    muj = next(s for s in undesa.parse_datos(doc, "mujeres") if s.codigo_ine == "724")
    assert muj.datos[0].valor == 50.0


def test_undesa_falla_si_cambian_los_anos_de_la_cabecera() -> None:
    with pytest.raises(RuntimeError, match="años"):
        undesa.transcribir(_desa_filas(anyos=(1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025)),
                           url="u", sha256="h")


def test_undesa_admitir_traduce_m49_a_iso() -> None:
    ctx = {"724": "ESP", "004": "AFG"}
    doc = undesa.transcribir(_desa_filas(), url="u", sha256="h")
    entry = CatalogEntry(source_id="undesa_migrant_stock_2024", serie_externa="total",
                         indicador="migrantes_internacionales", nombre="n",
                         periodicidad="anual", unidad="personas")
    decisiones = {}
    for s in UNDESA_MIGRANT_STOCK.parse(doc, entry):
        m49 = s.codigo_ine
        decisiones[m49] = (UNDESA_MIGRANT_STOCK.admitir(s, entry, ctx).decision, s.codigo_ine)
    assert decisiones["724"] == ("publicar", "ESP")
    assert decisiones["004"] == ("publicar", "AFG")
    assert decisiones["900"][0] == "filtrar"       # el Mundo no es un país


# ── xlsx «Strict» y catálogo ──────────────────────────────────────────────────

def _xlsx_strict() -> bytes:
    main = "http://purl.oclc.org/ooxml/spreadsheetml/main"
    rel = "http://purl.oclc.org/ooxml/officeDocument/relationships"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml",
                   f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                   f'<sheet name="Hoja" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://purl.oclc.org/ooxml/package/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{main}"><si><t>ISO3</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml",
                   f'<worksheet xmlns="{main}"><sheetData><row r="1">'
                   '<c r="A1" t="s"><v>0</v></c><c r="B1"><v>42</v></c>'
                   '</row></sheetData></worksheet>')
    return buf.getvalue()


def test_xlsx_lee_ooxml_strict() -> None:
    contenido = _xlsx_strict()
    assert xlsx.nombres_hojas(contenido) == ["Hoja"]
    assert xlsx.leer_hoja(contenido, nombre="Hoja") == [["ISO3", "42"]]


def test_las_cuatro_fuentes_tienen_adaptador_y_catalogo() -> None:
    for fuente in (UNDP_HDR, UNDESA_MIGRANT_STOCK, WIPO_GII, TI_CPI):
        assert SOURCES[fuente.source_id] is fuente
        assert load_series_catalog(source_id=fuente.source_id)
    idh = [r for r in load_series_catalog(source_id="undp_hdr_2025") if r.indicador == "idh"]
    assert {r.serie_externa for r in idh} == {"hdi", "hdi_f", "hdi_m"}


def test_undesa_tabla_3_porcentajes_en_su_propio_bloque() -> None:
    pct = _desa_filas()
    pct[1][5] = "International migrant stock as a percentage of the total population, both sexes"
    pct[1][13] = "International migrant stock as a percentage of the total population, males"
    pct[1][21] = "International migrant stock as a percentage of the total population, females"
    doc = undesa.transcribir(_desa_filas(), url="u", sha256="h", filas_pct=pct)
    esp = next(s for s in undesa.parse_datos(doc, "pct_total") if s.codigo_ine == "724")
    assert esp.datos[-1].valor == 107.0
    muj = next(s for s in undesa.parse_datos(doc, "pct_mujeres") if s.codigo_ine == "724")
    assert muj.datos[0].valor == 50.0
    # Sin la hoja de porcentajes el blob viejo no sirve para las series pct_*.
    viejo = undesa.transcribir(_desa_filas(), url="u", sha256="h")
    with pytest.raises(RuntimeError, match="porcentajes"):
        undesa.parse_datos(viejo, "pct_total")
