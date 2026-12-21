"""Tests de la fuente Hacienda — presupuestos municipales (CONPREL).

Los dos fixtures son recortes de ficheros REALES descargados de CONPREL el
2026-09-10 (Cataluña, CCAA=9), transcritos con `transcribir` y luego recortados
a un puñado de filas — no se ha inventado ni editado ninguna celda:

  · `hacienda_presupuestos_2020_recorte.json` — formato 2014-2024 (BIFF, `Tip`
    con dos ceros): una diputación (`D00`, que no es municipio), Abrera (`A00`,
    caso normal) y Argençola (`A00` con `Estado Inf.='N'`, cero FALSO).

  · `hacienda_presupuestos_2010_recorte.json` — formato 2010-2013 (BIFF,
    cabecera `Prov/Corp/Tipo` y `Tip` de una sola letra): una mancomunidad
    (`R`, no municipio) y Abrera (`A`, el mismo municipio con el código de tipo
    viejo). Sin normalizar `'A'` == `'A00'` esta fila se perdería entera.

Lo que se prueba: las tres trampas que fallan en SILENCIO (cuela una entidad
que no es municipio, publica un cero donde no hay dato, o pierde filas por un
cambio de esquema entre ejercicios), no el reparto exacto de columnas del
fichero real.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from datamaps_ingest import indicadores
from datamaps_ingest.pipeline import CatalogEntry, load_series_catalog
from datamaps_ingest.sources import hacienda

FIXTURES = Path(__file__).parent / "fixtures"
JSON_2020 = FIXTURES / "hacienda_presupuestos_2020_recorte.json"
JSON_2010 = FIXTURES / "hacienda_presupuestos_2010_recorte.json"


def _entry(serie_externa: str) -> CatalogEntry:
    return CatalogEntry(
        source_id="hacienda_central_informacion",
        serie_externa=serie_externa,
        indicador="presupuesto",
        nombre="Presupuesto municipal",
        periodicidad="anual",
        unidad="euros",
        nivel_filtro="municipio",
    )


def _parse(path: Path, serie_externa: str) -> dict[str, hacienda.HaciendaSerie]:
    payload = path.read_bytes()
    series = hacienda.parse_recurso(payload, serie_externa, nombre="Presupuesto", unidad="euros")
    return {s.cod: s for s in series}


# ── `serie_externa` ─────────────────────────────────────────────────────────


def test_serie_externa_se_parte_en_ejercicio_y_ccaa() -> None:
    assert hacienda.parse_serie_externa("2020:9") == (2020, 9)
    assert hacienda.parse_serie_externa("2010:17") == (2010, 17)


@pytest.mark.parametrize("malo", ["", "2020", "2020-9", "abcd:9", "9:2020"])
def test_serie_externa_mal_formada_lanza(malo: str) -> None:
    with pytest.raises(ValueError):
        hacienda.parse_serie_externa(malo)


def test_la_url_lleva_ccaa_ejercicio_y_publicacion_definitiva() -> None:
    url = hacienda.url_del_recurso("2020:9")
    assert "CCAA=9" in url
    assert "Ejercicio=2020" in url
    assert "TipoPublicacion=Definitiva" in url
    assert "TipoDato=Presupuestos" in url


# ── El código de municipio ───────────────────────────────────────────────────


def test_el_codigo_se_compone_de_provincia_y_correlativo() -> None:
    assert hacienda.normalizar_codigo("8", "1") == "08001"
    assert hacienda.normalizar_codigo("28", "79") == "28079"


def test_es_municipio_acepta_las_dos_formas_del_tipo() -> None:
    assert hacienda._es_municipio("A00")
    assert hacienda._es_municipio("A")
    assert not hacienda._es_municipio("D00")
    assert not hacienda._es_municipio("R")


# ── Parseo del fichero transcrito ───────────────────────────────────────────


def test_solo_se_publican_los_municipios_no_las_diputaciones() -> None:
    series = _parse(JSON_2020, "2020:9")
    assert "08001" in series  # Abrera
    assert all(s.nivel == "municipio" for s in series.values())
    # La diputación (Pr=8, Cor=0) no genera serie con código '08000'.
    assert "08000" not in series


def test_estado_inf_n_es_un_cero_falso_y_no_se_publica() -> None:
    """Argençola (08008) trae `Estado Inf.='N'`: no debe aparecer publicada."""
    series = _parse(JSON_2020, "2020:9")
    assert "08008" not in series


def test_abrera_2020_trae_el_gasto_total_no_los_ingresos() -> None:
    series = _parse(JSON_2020, "2020:9")
    assert series["08001"].datos[0].valor == 17411200.0
    assert series["08001"].datos[0].anyo == 2020
    assert series["08001"].datos[0].periodo == "2020"
    assert series["08001"].datos[0].periodo_codigo == "A"


def test_el_formato_2010_con_tip_de_una_letra_publica_el_mismo_municipio() -> None:
    """Sin normalizar 'A' == 'A00' esta fila entera se perdería (ver `_es_municipio`)."""
    series = _parse(JSON_2010, "2010:9")
    assert "08001" in series
    assert series["08001"].datos[0].anyo == 2010
    # La mancomunidad (Tip='R') no es municipio.
    assert "08001" not in {c for c, s in series.items() if s.nombre.endswith("Cm. Alt Penedes")}


def test_una_transcripcion_sin_filas_de_ayuntamiento_lanza() -> None:
    doc = {
        "recurso": "2020:9",
        "url": "u",
        "hoja": "x",
        "filas": [
            ["Pr", "Cor", "Tip", "Nombre", "Pobla", "Estado Inf. (*)",
             "Total ingresos", "Total gastos"],
            ["8", "0", "D00", "Diputación", "", "C", "1", "1"],
        ],
    }
    payload = json.dumps(doc).encode("utf-8")
    with pytest.raises(RuntimeError, match="ayuntamiento"):
        hacienda.parse_recurso(payload, "2020:9", nombre="Presupuesto", unidad="euros")


def test_todos_los_municipios_sin_informar_no_lanza() -> None:
    """Navarra en 2013: 272 filas de municipio, las 272 con `Estado Inf.='N'`.

    No es un fallo de parseo — es un hueco real de la fuente para ese
    (CCAA, ejercicio), como diciembre de 2020 en el SEPE — así que se publican
    cero series sin lanzar, y no se confunde con un cambio de esquema.
    """
    doc = {
        "recurso": "2013:14",
        "url": "u",
        "hoja": "x",
        "filas": [
            ["Pr", "Cor", "Tip", "Nombre", "Pobla", "Estado Inf. (*)",
             "Total ingresos", "Total gastos"],
            ["31", "1", "A", "Abáigar", "98", "N", "0", "0"],
            ["31", "2", "A", "Abárzuza", "556", "N", "0", "0"],
        ],
    }
    payload = json.dumps(doc).encode("utf-8")
    series = hacienda.parse_recurso(payload, "2013:14", nombre="Presupuesto", unidad="euros")
    assert series == []


# ── Política de admisión ────────────────────────────────────────────────────

FUENTE = indicadores.HACIENDA
CTX = {"08001", "28079"}


def test_publica_los_municipios_con_ubicacion() -> None:
    series = _parse(JSON_2020, "2020:9")
    assert FUENTE.admitir(series["08001"], _entry("2020:9"), CTX).decision == "publicar"


def test_un_municipio_sin_geometria_es_no_mapeable() -> None:
    serie = _parse(JSON_2010, "2010:9")["08001"]
    assert FUENTE.admitir(serie, _entry("2010:9"), set()).decision == "no_mapeable"


def test_el_nivel_filtro_del_catalogo_se_respeta() -> None:
    series = _parse(JSON_2020, "2020:9")
    entry = CatalogEntry(
        source_id="hacienda_central_informacion",
        serie_externa="2020:9",
        indicador="presupuesto",
        nombre="Presupuesto municipal",
        periodicidad="anual",
        unidad="euros",
        nivel_filtro="provincia",
    )
    assert FUENTE.admitir(series["08001"], entry, CTX).decision == "filtrar"


# ── El catálogo ───────────────────────────────────────────────────────────────


def _filas_conprel():
    # La misma fuente sirve desde la 104 la deuda viva (`deuda_viva:AAAA`,
    # `sources/hacienda_deuda.py`); estos tests son del presupuesto (CONPREL).
    return [f for f in load_series_catalog(source_id="hacienda_central_informacion")
            if f.indicador == "presupuesto"]


def test_el_catalogo_cubre_2010_2025_para_las_diecisiete_ccaa() -> None:
    recursos = {f.serie_externa for f in _filas_conprel()}
    esperado = {f"{anyo}:{ccaa}" for anyo in range(2010, 2026) for ccaa in range(1, 18)}
    assert recursos == esperado


def test_el_resto_de_la_fuente_es_la_deuda_viva_2010_2025() -> None:
    filas = load_series_catalog(source_id="hacienda_central_informacion")
    deuda = {f.serie_externa for f in filas if f.indicador == "deuda_viva_municipal"}
    assert deuda == {f"deuda_viva:{a}" for a in range(2010, 2026)}
    assert {f.indicador for f in filas} == {"presupuesto", "deuda_viva_municipal"}


def test_todas_las_filas_publican_el_mismo_indicador_y_unidad() -> None:
    filas = _filas_conprel()
    assert {f.unidad_publicada for f in filas} == {"euros"}
    assert {f.periodicidad for f in filas} == {"anual"}
    assert {f.nivel_filtro for f in filas} == {"municipio"}
