"""Lindes editoriales (154): el catalogo, su validacion y lo que comparte con el sync.

Sin BD. La integracion con `hist-ohm-sync` (convivencia, idempotencia, retirada cuando OHM
trae la correccion) esta en `test_hist_lindes_db.py`, que necesita `DATAMAPS_TEST_DB`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from shapely import wkb
from shapely.geometry import Point

from datamaps_ingest import hist_lindes as hl
from datamaps_ingest.hist_ohm import fixme_de, sql_metricas

CABECERA = ",".join(hl.COLUMNAS)
GEO_OK = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}


def _fila(**cambios) -> dict:
    f = {"clave": "alfa_1850", "polity_ref": "wikidata:Q1", "start_earliest": "1850-01-01",
         "start_latest": "1850-01-01", "end_earliest": "1900-01-01", "end_latest": "1900-01-01",
         "precision": "day", "geojson": "alfa.geojson", "metodo": "cosido",
         "fuente": "OpenHistoricalMap r2", "licencia_fuente": "CC0-1.0", "confianza": "probable",
         "sustituye": "2", "ohm_estado": "pendiente", "ohm_changeset": "", "ohm_relacion": "",
         "ohm_fecha": "", "ohm_motivo": "", "nota": "Cierra el contorno de Alfa."}
    f.update(cambios)
    return f


def _catalogo(tmp_path: Path, *filas: dict, geo: dict | None = GEO_OK) -> Path:
    d = tmp_path / "hist_lindes"
    d.mkdir(exist_ok=True)
    if geo is not None:
        (d / "alfa.geojson").write_text(json.dumps(geo), encoding="utf-8")
    ruta = tmp_path / "lindes.csv"
    lineas = ["# comentario", CABECERA]
    for f in filas:
        lineas.append(",".join(f'"{f[c]}"' for c in hl.COLUMNAS))
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def test_una_fila_buena_se_lee(tmp_path):
    (f,) = hl.lee_catalogo(_catalogo(tmp_path, _fila()))
    assert f.src_ref == "editorial:alfa_1850" and f.viva
    assert f.pg() == ("1850-01-01", "1850-01-01", "1900-01-01", "1900-01-01")
    assert f.sustituye == (2,)
    assert wkb.loads(bytes.fromhex(f.geom_hex)).area == pytest.approx(1.0)


@pytest.mark.parametrize("cambio, error", [
    ({"nota": ""}, "necesita nota"),
    ({"fuente": ""}, "necesita fuente"),
    ({"licencia_fuente": ""}, "necesita licencia_fuente"),
    ({"confianza": "segura"}, "confianza"),
    ({"metodo": "inventado"}, "metodo"),
    ({"clave": "Alfa-1850"}, "clave invalida"),
    ({"polity_ref": "Q1"}, "polity_ref"),
    ({"licencia_fuente": "CC-BY-SA-4.0"}, "no se puede contribuir"),
    ({"ohm_estado": "enviado"}, "sin ohm_changeset"),
    ({"ohm_estado": "no_contribuible", "licencia_fuente": "CC-BY-SA-4.0"}, "sin ohm_motivo"),
    ({"start_latest": "1849-01-01"}, "desordenadas"),
    ({"end_latest": "1850-01-01", "end_earliest": "1850-01-01"}, "vigencia vacia"),
    ({"start_earliest": "1850-13-01"}, "fecha imposible"),
    ({"sustituye": "r2"}, "sustituye"),
    ({"geojson": ""}, "falta geojson"),
    ({"geojson": "no_esta.geojson"}, "no existe"),
])
def test_filas_malas_abortan(tmp_path, cambio, error):
    with pytest.raises(ValueError, match=error):
        hl.lee_catalogo(_catalogo(tmp_path, _fila(**cambio)))


def test_claves_duplicadas(tmp_path):
    with pytest.raises(ValueError, match="duplicadas"):
        hl.lee_catalogo(_catalogo(tmp_path, _fila(), _fila()))


@pytest.mark.parametrize("geo, error", [
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]},
     "no valida"),
    ({"type": "LineString", "coordinates": [[0, 0], [1, 1]]}, "Polygon o MultiPolygon"),
    ({"type": "FeatureCollection", "features": []}, "UNA Feature"),
])
def test_geojson_malo(tmp_path, geo, error):
    with pytest.raises(ValueError, match=error):
        hl.lee_catalogo(_catalogo(tmp_path, _fila(), geo=geo))


def test_no_contribuible_con_motivo_y_en_ohm_sin_geojson(tmp_path):
    filas = hl.lee_catalogo(_catalogo(
        tmp_path,
        _fila(licencia_fuente="CC-BY-SA-4.0", ohm_estado="no_contribuible",
              ohm_motivo="dibujada sobre un mapa de Wikimedia (CC BY-SA)"),
        _fila(clave="beta", geojson="", ohm_estado="en_ohm", ohm_relacion="99")))
    assert [f.viva for f in filas] == [True, False]
    assert filas[1].geom_hex is None and filas[1].ohm_relacion == 99


def test_fecha_antes_de_cristo_en_anio_astronomico(tmp_path):
    (f,) = hl.lee_catalogo(_catalogo(tmp_path, _fila(
        start_earliest="-0027-01-16", start_latest="-0027-01-16", precision="day")))
    assert f.pg()[0] == "0028-01-16 BC"


# ── El catalogo real ─────────────────────────────────────────────────────────


def test_el_catalogo_real_se_lee_y_chile_es_la_que_se_espera():
    filas = {f.clave: f for f in hl.lee_catalogo()}
    chile = filas["chile_1898_puna"]
    assert chile.polity_ref == "wikidata:Q298" and chile.sustituye == (2936894,)
    assert chile.pg() == ("1898-11-02", "1898-11-02", "1899-03-24", "1899-03-24")
    assert chile.licencia_fuente == "CC0-1.0" and chile.ohm_estado == "pendiente"
    g = wkb.loads(bytes.fromhex(chile.geom_hex))
    assert g.is_valid and g.geom_type == "MultiPolygon"
    # Cosida en la Puna: la de r2943070 (1893-1898) mide 100,5479; la de 1898, 100,5461.
    assert g.area == pytest.approx(100.546062, abs=1e-5)
    # El puente cae justo sobre la way 205070193 que le falta a la relacion: sus dos nodos
    # son vertices del contorno.
    for nodo in ((-68.3471918, -26.814429), (-68.2989706, -26.8737666)):
        assert g.boundary.distance(Point(nodo)) < 1e-7


# ── Lo que comparte con el sync y con la cola ────────────────────────────────


def test_fixme_de_junta_todas_las_variantes():
    assert fixme_de({"fixme": "a", "fixme:s": "b", "FIXME": "c", "name": "x"}) == "c | a | b"
    assert fixme_de({"name": "x", "fixme": " "}) is None


def test_avisos_del_estado_editorial():
    est = hl.EstadoEditorial({"chile": ["ohm_relation:2936894"]}, {})
    (aviso,) = est.avisos()
    assert "chile redundante" in aviso and "en_ohm" in aviso


def _migraciones() -> Path:
    for base in (Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"):
        if base.is_dir():
            return base
    pytest.skip("no se encuentran las migraciones")
    return Path()


def test_la_semilla_154_declara_los_mismos_params_que_el_worker():
    from datamaps_ingest.worker import COMANDOS

    (ruta,) = _migraciones().glob("154_*.up.sql")
    sql = ruta.read_text(encoding="utf-8")
    semilla = sql[sql.index("INSERT INTO ops.comando"):].split(";", 1)[0]
    assert "'hist-lindes-load'" in semilla
    nombres = set(re.findall(r'"nombre":"([a-z_]+)"', semilla))
    assert nombres == set(COMANDOS["hist-lindes-load"].params)


def test_metricas_ohm_sql_esta_al_dia():
    """`scripts/metricas_ohm.sql` se genera desde METRICAS y COMPROBACIONES."""
    for base in (Path("/scripts"), Path(__file__).resolve().parents[2] / "scripts"):
        f = base / "metricas_ohm.sql"
        if f.is_file():
            assert f.read_text(encoding="utf-8") == sql_metricas(), (
                "regenera scripts/metricas_ohm.sql con hist_ohm.sql_metricas()")
            return
    pytest.skip("no se encuentra scripts/metricas_ohm.sql")
