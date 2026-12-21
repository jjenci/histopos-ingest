"""La tubería común de las fuentes de fronteras con interpretación propia (160), sin BD ni red.

Lo que corre en el CI: versión fijada, geometría, las reglas de `_valida_lote`, y sobre todo
que el watcher no ingiere nunca una de estas fuentes por su cuenta. La carga de verdad, contra
Postgres, está en `test_hist_fuentes_db.py`.
"""
from __future__ import annotations

import importlib.util
import json
import re
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import shapely
from click.testing import CliRunner
from shapely import wkb
from shapely.geometry import box, mapping

from datamaps_ingest import catalog, hist_fuentes, vigilancia, worker
from datamaps_ingest.cli import main
from datamaps_ingest.hist_fuentes import (
    Anexo,
    Captura,
    Codigo,
    EvidenciaIdentidad,
    FilaInforme,
    Fuente,
    Linde,
    Lote,
    Nombre,
    Pin,
    Propuesta,
    Relacion,
    Unidad,
    VersionNoFijada,
    Vigencia,
    exige_sha256,
    normaliza_geometria,
    pin,
    pines,
    une_geometrias,
)
from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.pipeline import Huella
from datamaps_ingest.vigilancia import Estado, Fila, decidir

AHORA = datetime(2026, 11, 4, 12, tzinfo=UTC)
VIG = Vigencia("1800-01-01", "1800-01-01", "1900-01-01", "1900-01-01")
#: Comando de la cola → fuente. El «corto» del comando no sale del `source_id`.
COMANDO_DE = {
    "cliopatria": "hist-cliopatria-sync",
    "historical_basemaps": "hist-hbm-sync",
    "cshapes_2_0": "hist-cshapes-sync",
    "chronoatlas": "hist-chronoatlas-sync",
}
FUENTE = Fuente(
    source_id="cliopatria", interpretacion="cliopatria", titulo="Juguete", autor="pruebas",
    url="https://example.org/juguete", licencia_spdx="CC-BY-4.0", atribucion="Juguete, CC BY 4.0",
    esquema="cliopatria", prefijo_src="cliopatria:",
)


def _migracion() -> str:
    for raiz in (Path("/db/migrations"), Path(__file__).resolve().parents[2] / "db/migrations"):
        ruta = raiz / "160_fronteras_historicas_fuentes.up.sql"
        if ruta.is_file():
            return ruta.read_text(encoding="utf-8")
    raise AssertionError("no encuentro la migración 160")


def _caja(*coords: float) -> dict[str, Any]:
    return mapping(box(*coords))


def _carga(ewkb: bytes | None) -> Any:
    assert ewkb is not None
    return wkb.loads(ewkb)


# ── Versión fijada ────────────────────────────────────────────────────────────


def test_las_cuatro_fuentes_tienen_version_fijada_con_sha256() -> None:
    filas = pines()
    assert {p.source_id for p in filas} == set(hist_fuentes.ADAPTADORES)
    for p in filas:
        assert re.fullmatch(r"[0-9a-f]{64}", p.sha256), p
        assert p.version and p.url.startswith("https://")


def test_pin_da_la_primera_fila_o_la_de_un_fichero() -> None:
    assert pin("cshapes_2_0").fichero == "CShapes-2.0.geojson"
    assert pin("cshapes_2_0", "CShapes-2.0.geojson").bytes == 26344671
    # Sin tamaño en el CSV es None, no 0.
    assert pin("chronoatlas").bytes is None


def test_una_fuente_o_un_fichero_sin_fijar_no_se_ingiere() -> None:
    with pytest.raises(VersionNoFijada, match="sin versión fijada"):
        pin("no_existe")
    with pytest.raises(VersionNoFijada, match="otro.geojson"):
        pin("cshapes_2_0", "otro.geojson")


def test_pin_lee_otro_csv(tmp_path: Path) -> None:
    ruta = tmp_path / "v.csv"
    ruta.write_text("source_id,version,ref,url,fichero,sha256,bytes,revisado,nota\n"
                    "f,1,r,https://x,a.bin,abc,3,2026-11-04,n\n", encoding="utf-8")
    assert pin("f", path=ruta) == Pin("f", "1", "r", "https://x", "a.bin", "abc", 3,
                                      "2026-11-04", "n")


def test_exige_sha256_acepta_lo_fijado_y_rechaza_lo_demas() -> None:
    contenido = b"hola"
    bueno = Pin("f", "1", "", "https://x", "a", hist_fuentes.sha256(contenido), 4, "", "")
    assert exige_sha256(contenido, bueno) == bueno.sha256
    with pytest.raises(VersionNoFijada, match="No se ingiere") as e:
        exige_sha256(b"hola!", bueno)
    # El mensaje dice qué se esperaba y qué llegó: es lo que mira quien revisa.
    assert bueno.sha256 in str(e.value)
    assert hist_fuentes.sha256(b"hola!") in str(e.value)


# ── Geometría ─────────────────────────────────────────────────────────────────


def test_un_poligono_sano_sale_como_multipolygon_con_srid() -> None:
    ewkb, motivo = normaliza_geometria(_caja(0, 0, 2, 2))
    g = _carga(ewkb)
    assert motivo == ""
    assert (g.geom_type, shapely.get_srid(g), g.area) == ("MultiPolygon", 4326, 4.0)
    assert g.is_valid


def test_una_autointerseccion_se_repara() -> None:
    lazo = {"type": "Polygon", "coordinates": [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]]}
    assert not shapely.geometry.shape(lazo).is_valid
    g = _carga(normaliza_geometria(lazo)[0])
    assert g.is_valid and g.geom_type == "MultiPolygon"
    assert g.area == pytest.approx(2.0)


def test_el_solape_entre_partes_no_se_convierte_en_agujero() -> None:
    """Con el `make_valid` por defecto (`linework`) esto daba 6: el solape desaparecía."""
    solapa = {"type": "MultiPolygon", "coordinates": [
        [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]],
        [[[1, 1], [3, 1], [3, 3], [1, 3], [1, 1]]],
    ]}
    g = _carga(normaliza_geometria(solapa)[0])
    assert g.is_valid
    assert g.area == pytest.approx(7.0)


@pytest.mark.parametrize("nombre,geojson", [
    ("area cero", {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [2, 2], [0, 0]]]}),
    ("colapsa en la rejilla",
     {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1e-9], [0, 0]]]}),
    ("linea", {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}),
    ("punto", {"type": "Point", "coordinates": [0, 0]}),
    ("coleccion de lineas", {"type": "GeometryCollection", "geometries": [
        {"type": "LineString", "coordinates": [[5, 5], [6, 6]]}]}),
    ("coleccion vacia", {"type": "GeometryCollection", "geometries": []}),
    ("sin coordenadas", {"type": "Polygon", "coordinates": []}),
    ("nada", None),
])
def test_lo_que_no_es_superficie_se_rechaza_como_vacio(nombre: str, geojson: Any) -> None:
    assert normaliza_geometria(geojson) == (None, hist_fuentes.MOTIVO_GEOM_VACIA), nombre


def test_de_una_geometrycollection_se_queda_con_las_superficies() -> None:
    g = _carga(normaliza_geometria({"type": "GeometryCollection", "geometries": [
        _caja(0, 0, 1, 1),
        {"type": "LineString", "coordinates": [[5, 5], [6, 6]]},
        {"type": "Point", "coordinates": [9, 9]},
    ]})[0])
    assert g.geom_type == "MultiPolygon" and g.is_valid
    assert g.area == pytest.approx(1.0)
    assert g.bounds == (0, 0, 1, 1)


@pytest.mark.parametrize("cajas,area,partes", [
    ([(0, 0, 2, 2), (1, 1, 3, 3)], 7.0, 1),    # se pisan
    ([(0, 0, 1, 1), (1, 0, 2, 1)], 2.0, 1),    # comparten arista
    ([(0, 0, 1, 1), (5, 5, 6, 6)], 2.0, 2),    # separadas
])
def test_una_coleccion_siempre_da_un_multipolygon_valido(cajas: list, area: float,
                                                         partes: int) -> None:
    """Una GeometryCollection es válida aunque sus polígonos se pisen; un MultiPolygon, no."""
    coleccion = {"type": "GeometryCollection", "geometries": [_caja(*c) for c in cajas]}
    g = _carga(normaliza_geometria(coleccion)[0])
    assert g.is_valid
    assert g.area == pytest.approx(area)
    assert len(g.geoms) == partes


@pytest.mark.parametrize("cuerpo", [
    [[[170, 0], [190, 0], [190, 10], [170, 10], [170, 0]]],      # longitud
    [[[0, 80], [10, 80], [10, 95], [0, 95], [0, 80]]],           # latitud
    [[[-200, 0], [-170, 0], [-170, 10], [-200, 10], [-200, 0]]],
])
def test_fuera_de_epsg_4326_se_rechaza(cuerpo: list) -> None:
    ewkb, motivo = normaliza_geometria({"type": "Polygon", "coordinates": cuerpo})
    assert ewkb is None
    assert motivo.startswith(hist_fuentes.MOTIVO_GEOM_ROTA)
    assert "EPSG:4326" in motivo


def test_justo_en_el_limite_entra() -> None:
    assert normaliza_geometria(_caja(170, 80, 180, 90))[1] == ""


def test_la_z_se_quita() -> None:
    g = _carga(normaliza_geometria({"type": "Polygon", "coordinates": [
        [[0, 0, 5], [1, 0, 5], [1, 1, 7], [0, 0, 5]]]})[0])
    assert not g.has_z
    assert g.area == pytest.approx(0.5)


@pytest.mark.parametrize("geojson", [
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0]]]},                  # anillo imposible
    {"type": "Inventado", "coordinates": [1]},
    {"coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},                     # sin tipo
])
def test_una_excepcion_de_geos_rechaza_la_fila_y_no_la_carga(geojson: Any) -> None:
    ewkb, motivo = normaliza_geometria(geojson)
    assert ewkb is None
    assert motivo.startswith(hist_fuentes.MOTIVO_GEOM_ROTA)
    assert len(motivo) <= 200


@pytest.mark.parametrize("raro", [float("inf"), float("nan")])
def test_una_coordenada_no_finita_se_rechaza(raro: float) -> None:
    ewkb, motivo = normaliza_geometria(
        {"type": "Polygon", "coordinates": [[[0, 0], [raro, 0], [1, 1], [0, 0]]]})
    assert ewkb is None and motivo


def test_la_geometria_cae_en_la_rejilla_y_es_estable() -> None:
    """La idempotencia de la carga vive de esto: lo mismo da siempre los mismos bytes."""
    geo = _caja(0.123456789, 0.1, 1.987654321, 1.1)
    a, b = normaliza_geometria(geo)[0], normaliza_geometria(geo)[0]
    assert a == b
    xs = [x for x, _ in _carga(a).geoms[0].exterior.coords]
    assert all(abs(x / hist_fuentes.REJILLA - round(x / hist_fuentes.REJILLA)) < 1e-6 for x in xs)
    assert shapely.equals(_carga(normaliza_geometria(mapping(_carga(a)))[0]), _carga(a))


# ── Unir partes ───────────────────────────────────────────────────────────────


def test_une_geometrias_nada_una_y_varias() -> None:
    assert une_geometrias([]) is None
    a = normaliza_geometria(_caja(0, 0, 1, 1))[0]
    assert une_geometrias([a]) == a
    b = normaliza_geometria(_caja(5, 5, 6, 6))[0]
    g = _carga(une_geometrias([a, b]))
    assert (g.geom_type, shapely.get_srid(g), len(g.geoms)) == ("MultiPolygon", 4326, 2)
    assert g.area == pytest.approx(2.0)


def test_une_geometrias_funde_lo_que_se_toca_y_el_orden_no_importa() -> None:
    a = normaliza_geometria(_caja(0, 0, 1, 1))[0]
    b = normaliza_geometria(_caja(1, 0, 2, 1))[0]
    c = normaliza_geometria(_caja(0.5, 0, 1.5, 1))[0]
    g = _carga(une_geometrias([a, b, c]))
    assert g.is_valid and len(g.geoms) == 1
    assert g.area == pytest.approx(2.0)
    assert une_geometrias([c, b, a]) == une_geometrias([a, b, c])


# ── _valida_lote ──────────────────────────────────────────────────────────────


def _unidad(clave: str = "A", **kw: Any) -> Unidad:
    return Unidad(clave, [Nombre(clave)], VIG, **kw)


def _linde(unidad: str = "A", src: str = "cliopatria:1") -> Linde:
    return Linde(unidad, src, f"fila {src}", b"", VIG)


def test_un_lote_correcto_pasa() -> None:
    hist_fuentes._valida_lote(FUENTE, Lote(
        unidades=[_unidad("A"), _unidad("B", codigos=[Codigo("wikidata_fuente", "Q1")])],
        lindes=[_linde("A"), _linde("B", "cliopatria:2")],
        relaciones=[Relacion("A", "B", "vassal_of", "r1", VIG)],
    ))


@pytest.mark.parametrize("esquema", sorted(hist_fuentes.ESQUEMAS_PROHIBIDOS))
def test_un_codigo_de_esquema_reservado_aborta(esquema: str) -> None:
    lote = Lote(unidades=[_unidad(codigos=[Codigo(esquema, "x")])])
    with pytest.raises(ValueError, match="reservado"):
        hist_fuentes._valida_lote(FUENTE, lote)


def test_un_esquema_principal_reservado_aborta() -> None:
    """Sin esto, la clave de cada unidad acabaría como código `wikidata` y la fundiría el sync."""
    from dataclasses import replace

    with pytest.raises(ValueError, match="reservado"):
        hist_fuentes._valida_lote(replace(FUENTE, esquema="wikidata"), Lote(unidades=[_unidad()]))


@pytest.mark.parametrize("src", ["ohm_relation:1", "ohm:relation/1", "editorial:x", "otra:1"])
def test_un_src_ref_reservado_o_ajeno_aborta(src: str) -> None:
    with pytest.raises(ValueError, match="prefijo reservado"):
        hist_fuentes._valida_lote(FUENTE, Lote(unidades=[_unidad()], lindes=[_linde(src=src)]))


def test_el_prefijo_de_la_fuente_no_salva_a_un_reservado() -> None:
    """Aunque una fuente declarase `editorial:` como suyo: esa precedencia es de otro."""
    from dataclasses import replace

    f = replace(FUENTE, prefijo_src="editorial:")
    with pytest.raises(ValueError, match="prefijo reservado"):
        hist_fuentes._valida_lote(f, Lote(unidades=[_unidad()], lindes=[_linde(src="editorial:1")]))


def test_una_linde_de_una_unidad_desconocida_aborta() -> None:
    with pytest.raises(ValueError, match="sin unidad"):
        hist_fuentes._valida_lote(FUENTE, Lote(unidades=[_unidad("A")], lindes=[_linde("B")]))


def test_una_relacion_con_una_unidad_desconocida_aborta() -> None:
    with pytest.raises(ValueError, match="desconocida"):
        hist_fuentes._valida_lote(FUENTE, Lote(
            unidades=[_unidad("A")], relaciones=[Relacion("A", "X", "vassal_of", "r1", VIG)]))


def test_una_relacion_con_src_ref_reservado_aborta() -> None:
    with pytest.raises(ValueError, match="reservado"):
        hist_fuentes._valida_lote(FUENTE, Lote(
            unidades=[_unidad("A"), _unidad("B")],
            relaciones=[Relacion("A", "B", "vassal_of", "editorial:1", VIG)]))


@pytest.mark.parametrize("lote,motivo", [
    (Lote(unidades=[_unidad("A"), _unidad("A")]), "unidades repetidas"),
    (Lote(unidades=[_unidad()], lindes=[_linde(), _linde()]), "src_ref repetidos"),
    (Lote(unidades=[_unidad("A"), _unidad("B")],
          relaciones=[Relacion("A", "B", "vassal_of", "r", VIG),
                      Relacion("B", "A", "vassal_of", "r", VIG)]), "src_ref repetido"),
    (Lote(informe=[hist_fuentes.FilaInforme("x", "cargada"),
                   hist_fuentes.FilaInforme("x", "cargada")]), "locators repetidos"),
])
def test_lo_repetido_aborta(lote: Lote, motivo: str) -> None:
    with pytest.raises(ValueError, match=motivo):
        hist_fuentes._valida_lote(FUENTE, lote)


def test_una_unidad_sin_nombre_aborta_antes_de_escribir() -> None:
    with pytest.raises(ValueError, match="sin nombre"):
        hist_fuentes._valida_lote(FUENTE, Lote(unidades=[Unidad("A", [Nombre("  ")], VIG)]))


def test_los_nombres_quedan_sin_repetir_y_con_un_solo_primario() -> None:
    u = Unidad("A", [Nombre(" Alfa "), Nombre("Alfa"), Nombre("Alpha", primario=True),
                     Nombre("Alpha", primario=True)], VIG)
    assert [(n.texto, n.primario) for n in hist_fuentes._nombres_deseados(u)] == [
        ("Alfa", False), ("Alpha", True)]
    u = Unidad("A", [Nombre("Alfa"), Nombre("Beta")], VIG)
    assert [n.primario for n in hist_fuentes._nombres_deseados(u)] == [True, False]


def test_los_esquemas_reservados_son_los_que_leen_el_sync_y_el_espejo() -> None:
    assert {"wikidata", "ohm_relation", "superseded_by", "iso_3166_1_alpha3", "iso_3166_1_alpha2",
            "iso_3166_3", "hist_polity", "hist_territory"} <= hist_fuentes.ESQUEMAS_PROHIBIDOS
    # El QID que declara la fuente tiene su esquema, y no es uno de ellos.
    assert "wikidata_fuente" not in hist_fuentes.ESQUEMAS_PROHIBIDOS


# ── El watcher: un cambio de una fuente de fronteras nunca se ingiere solo ───────


class SesionFalsa:
    """Como `PoliteSession`: devuelve un `PoliteResponse` de verdad, sin `.text` ni `.status_code`.

    Una respuesta falsa con esos dos atributos ocultó que la vigilancia fallaba en todas las
    pasadas contra la red real.
    """

    def __init__(self, cuerpo: Any = None, cabeceras: dict[str, str] | None = None,
                 status: int = 200) -> None:
        self.cuerpo, self.cabeceras, self.status = cuerpo, cabeceras or {}, status
        self.pedido: list[str] = []

    def responde(self, url: str) -> PoliteResponse:
        return PoliteResponse(url, self.status, json.dumps(self.cuerpo).encode(), self.cabeceras)

    def get(self, url: str) -> PoliteResponse:
        self.pedido.append("GET " + url)
        return self.responde(url)

    def head(self, url: str) -> PoliteResponse:
        self.pedido.append("HEAD " + url)
        return self.responde(url)


def _huella(source_id: str, valor: str = "v1", tam: str = "1") -> Huella:
    v = hist_fuentes.VIGILABLES[source_id]
    if isinstance(v, hist_fuentes.VigilaHead):
        s = SesionFalsa(cabeceras={"ETag": valor, "Last-Modified": "ayer", "Content-Length": tam})
    elif v.release:
        s = SesionFalsa({"tag_name": valor})
    else:
        s = SesionFalsa([{"sha": valor}])
    return v.huella(s, [])


def _huella_del_pin(source_id: str) -> Huella:
    """Lo que publica hoy la fuente, si sigue siendo lo fijado."""
    v, p = hist_fuentes.VIGILABLES[source_id], pin(source_id)
    if isinstance(v, hist_fuentes.VigilaHead):
        return _huella(source_id, "e", str(p.bytes))
    return _huella(source_id, p.version if v.release else p.ref)


def _decide(source_id: str, nueva: Huella, estado: Estado | None, **kw: Any) -> vigilancia.Decision:
    fuente = hist_fuentes.VIGILABLES[source_id]
    fila = Fila(source_id, "release", 30, 168, estado)
    return decidir(fila, nueva, AHORA, puede_ingerir=not fuente.solo_revision,
                   puede_descubrir=hasattr(fuente, "descubrir"), **kw)


def test_las_vigilables_son_las_cuatro_y_ninguna_puede_ingerir() -> None:
    assert set(hist_fuentes.VIGILABLES) == set(hist_fuentes.ADAPTADORES)
    for source_id, v in hist_fuentes.VIGILABLES.items():
        assert v.solo_revision is True, source_id
        assert hasattr(v, "huella")
        # Sin `descubrir`, tampoco se podría encolar un series-discover.
        assert not hasattr(v, "descubrir")
        # Y no son adaptadores de series: `series-ingest` no sabría qué hacer con ellas.
        assert not hasattr(v, "ingest")


def test_la_huella_lee_lo_justo_sin_bajar_el_fichero() -> None:
    s = SesionFalsa({"tag_name": "v0.2.1"})
    h = hist_fuentes.VigilaGitHub("o/r", release=True).huella(s, [])
    assert s.pedido == ["GET https://api.github.com/repos/o/r/releases/latest"]
    assert h.detalle["observado"] == "v0.2.1"
    assert h.forma == h.valor  # por eso todo cambio sale `estructural`
    assert h.http_status == 200

    s = SesionFalsa([{"sha": "abc"}])
    h = hist_fuentes.VigilaGitHub("o/r").huella(s, [])
    assert s.pedido == ["GET https://api.github.com/repos/o/r/commits?per_page=1"]
    assert h.detalle["observado"] == "abc"

    s = SesionFalsa(cabeceras={"ETag": "e1", "Last-Modified": "lm"})
    h = hist_fuentes.VigilaHead("https://x/f.geojson").huella(s, [])
    assert s.pedido == ["HEAD https://x/f.geojson"]
    assert h.forma == h.valor
    assert h.detalle == {"etag": "e1", "last_modified": "lm"}
    assert h.http_status == 200


def test_la_huella_lee_la_interfaz_real_de_la_sesion() -> None:
    """`PoliteResponse` no tiene `.text` ni `.status_code`: el campo se llama `status`."""
    s = SesionFalsa({"tag_name": "v1"}, status=203)
    assert hist_fuentes.VigilaGitHub("o/r", release=True).huella(s, []).http_status == 203
    s = SesionFalsa(cabeceras={"ETag": "e1"}, status=204)
    assert hist_fuentes.VigilaHead("https://x/f").huella(s, []).http_status == 204


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.VIGILABLES))
def test_lo_publicado_distinto_del_pin_no_es_la_baseline(source_id: str) -> None:
    """Un cambio entre el pin y la primera pasada quedaba como ya ingerido, sin aviso."""
    d = _decide(source_id, _huella(source_id, "otra", "123"), None, tiene_capturas=True)
    assert d.resultado == "nuevos_datos"
    assert d.acciones == []
    assert d.estado.requiere_revision is True
    assert d.estado.huella_ingerida is None


def test_sin_fuente_no_se_compara_con_ningun_pin() -> None:
    h = hist_fuentes.VigilaGitHub("o/r").huella(SesionFalsa([{"sha": "x"}]), [])
    assert "distinta_del_pin" not in h.detalle
    s = SesionFalsa(cabeceras={"ETag": "e"})  # sin Content-Length no se sabe nada
    h = hist_fuentes.VigilaHead("https://x", source_id="cshapes_2_0").huella(s, [])
    assert "distinta_del_pin" not in h.detalle


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.VIGILABLES))
def test_un_cambio_de_huella_no_encola_nada_y_marca_revision(source_id: str) -> None:
    v1, v2 = _huella(source_id, "v1"), _huella(source_id, "v2")
    assert v1.valor != v2.valor
    previo = Estado(source_id, huella=v1.valor, huella_ingerida=v1.valor, forma=v1.forma,
                    ultimo_resultado="baseline")
    d = _decide(source_id, v2, previo)
    assert d.acciones == []
    assert d.estado.requiere_revision is True
    assert d.estado.motivo_revision
    assert d.estado.huella_ingerida == v1.valor  # nadie lo ha ingerido
    assert d.estado.huella_encolada is None
    assert d.resultado == "estructural"


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.VIGILABLES))
def test_la_primera_observacion_sin_capturas_tampoco_encola(source_id: str) -> None:
    """Para una fuente de series, esto ENCOLA la ingesta (`baseline` sin capturas)."""
    d = _decide(source_id, _huella(source_id), None, tiene_capturas=False)
    assert d.resultado == "nuevos_datos"
    assert d.acciones == []
    assert d.estado.requiere_revision is True
    assert d.estado.huella_ingerida is None
    assert d.estado.huella_encolada is None


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.VIGILABLES))
def test_forzar_tampoco_encola(source_id: str) -> None:
    previo = Estado(source_id, huella="x", huella_ingerida="x", forma="x")
    d = _decide(source_id, _huella(source_id), previo, forzar=True)
    assert d.acciones == [] and d.estado.requiere_revision is True
    d = _decide(source_id, _huella(source_id), None, forzar=True)
    assert d.acciones == [] and d.estado.requiere_revision is True


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.VIGILABLES))
def test_la_primera_observacion_con_capturas_es_la_baseline(source_id: str) -> None:
    h = _huella_del_pin(source_id)
    assert "distinta_del_pin" not in h.detalle
    d = _decide(source_id, h, None, tiene_capturas=True)
    assert d.resultado == "baseline"
    assert d.acciones == []
    assert d.estado.requiere_revision is False
    assert d.estado.huella_ingerida == h.valor


def test_la_misma_huella_otra_vez_ni_avisa_ni_encola() -> None:
    h = _huella("cliopatria")
    previo = Estado("cliopatria", huella=h.valor, huella_ingerida=h.valor, forma=h.forma)
    d = _decide("cliopatria", h, previo)
    assert d.resultado == "sin_cambio" and d.acciones == []


def test_un_cambio_ya_avisado_no_repite_el_evento() -> None:
    v1, v2 = _huella("cliopatria", "v1"), _huella("cliopatria", "v2")
    previo = Estado("cliopatria", huella=v1.valor, huella_ingerida=v1.valor, forma=v1.forma)
    primera = _decide("cliopatria", v2, previo)
    segunda = _decide("cliopatria", v2, primera.estado)
    assert primera.evento is True and segunda.evento is False
    assert segunda.acciones == [] and segunda.estado.requiere_revision is True


def test_aceptar_la_revision_es_lo_unico_que_mueve_la_referencia() -> None:
    """Tras revisar y cargar a mano: `watch --aceptar` y el siguiente sondeo ya es sin cambio."""
    v1, v2 = _huella("cliopatria", "v1"), _huella("cliopatria", "v2")
    previo = Estado("cliopatria", huella=v1.valor, huella_ingerida=v1.valor, forma=v1.forma)
    e = _decide("cliopatria", v2, previo).estado

    class Repo:
        def filas(self, _s: str | None) -> list[Fila]:
            return [Fila("cliopatria", "release", 30, 168, e)]

        def guardar(self, _e: Estado) -> None: ...
        def registrar_evento(self, *_a: Any, **_k: Any) -> None: ...
        def commit(self) -> None: ...

    assert vigilancia.aceptar(Repo(), "cliopatria", AHORA)  # type: ignore[arg-type]
    assert e.requiere_revision is False
    assert _decide("cliopatria", v2, e).resultado == "sin_cambio"


@pytest.mark.parametrize("metodo,sondeos", [("release", 4), ("reingesta", 0)])
def test_una_pasada_entera_del_watcher_no_encola_ninguna(metodo: str, sondeos: int) -> None:
    """`vigilar` de punta a punta, con las `VIGILABLES` de verdad y una sesión falsa. También con
    una fila de `ops.calendario` editada a mano: se ve como revisión, no se salta en silencio."""

    class Repo:
        def __init__(self) -> None:
            self.encolado: list[Any] = []
            self.guardado: dict[str, Estado] = {}

        def filas(self, source: str | None) -> list[Fila]:
            return [Fila(s, metodo, 30, 168, self.guardado.get(s))
                    for s in hist_fuentes.VIGILABLES if source in (None, s)]

        def tiene_capturas(self, _s: str) -> bool:
            return False

        def ultimo_run(self, _s: str) -> None:
            return None

        def estado_job(self, _j: int) -> None:
            return None

        def guardar(self, e: Estado) -> None:
            self.guardado[e.source_id] = e

        def marcar_sin_cambio(self, e: Estado) -> None:
            self.guardado[e.source_id] = e

        def registrar_evento(self, *_a: Any, **_k: Any) -> None: ...

        def encolar(self, accion: Any) -> tuple[int | None, bool]:
            self.encolado.append(accion)
            return 1, True

        def commit(self) -> None: ...

    class Sesion(SesionFalsa):
        def get(self, url: str) -> PoliteResponse:
            self.pedido.append(url)
            cuerpo = {"tag_name": "v9"} if "releases" in url else [{"sha": "s9"}]
            return SesionFalsa(cuerpo).responde(url)

        def head(self, url: str) -> PoliteResponse:
            self.pedido.append(url)
            return SesionFalsa(cabeceras={"ETag": "e9"}).responde(url)

    repo = Repo()
    sesion = Sesion()
    vigilancia.vigilar(repo, AHORA, fuentes=dict(hist_fuentes.VIGILABLES), catalogo=[],
                       sesion=sesion, out=lambda _: None)
    assert len(sesion.pedido) == sondeos
    assert repo.encolado == []
    assert set(repo.guardado) == set(hist_fuentes.VIGILABLES)
    assert all(e.requiere_revision for e in repo.guardado.values())


# ── Calendario y comandos ─────────────────────────────────────────────────────


def test_el_calendario_real_es_coherente() -> None:
    filas = vigilancia.load_calendario()
    catalogo = {r.source_id for r in catalog.load_source_catalog()}
    errores = vigilancia.validar_calendario(filas, catalogo,
                                            adaptadores=vigilancia.fuentes_vigilables())
    assert errores == []


def test_el_calendario_vigila_las_cuatro_sin_reingesta_ni_manual() -> None:
    por_fuente = {f.source_id: f for f in vigilancia.load_calendario()}
    for source_id in hist_fuentes.VIGILABLES:
        assert por_fuente[source_id].metodo in vigilancia.METODOS_CON_HUELLA, source_id
    assert vigilancia.soporta("cliopatria", "release", vigilancia.fuentes_vigilables())


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.VIGILABLES))
def test_reingesta_no_vale_para_una_fuente_solo_revision(source_id: str) -> None:
    """«Nunca encola» no puede depender de lo que diga el CSV."""
    fuentes = vigilancia.fuentes_vigilables()
    errores = vigilancia.validar_calendario(
        [vigilancia.FilaCalendario(source_id, "reingesta", 30)], {source_id}, adaptadores=fuentes)
    assert len(errores) == 1 and "solo_revision" in errores[0]
    # Y aunque una fila editada en ops.calendario llegue hasta aquí.
    d = decidir(Fila(source_id, "reingesta", 30, 168, None), None, AHORA, puede_ingerir=False)
    assert d.acciones == []
    assert d.estado.requiere_revision is True
    assert d.estado.huella_encolada is None


def test_reingesta_sigue_encolando_las_fuentes_de_series() -> None:
    d = decidir(Fila("ine", "reingesta", 30, 168, None), None, AHORA)
    assert [a.comando for a in d.acciones] == ["series-ingest"]


def test_las_fuentes_estan_en_el_catalogo_con_su_licencia() -> None:
    por_fuente = {r.source_id: r for r in catalog.load_source_catalog()}
    assert set(hist_fuentes.ADAPTADORES) <= set(por_fuente)


def test_adaptadores_y_comandos_coinciden() -> None:
    assert set(COMANDO_DE) == set(hist_fuentes.ADAPTADORES)
    for source_id, comando in COMANDO_DE.items():
        assert comando in worker.COMANDOS, comando
        assert comando in main.commands, comando
        # El worker solo expone el simulacro: las rutas son de terminal.
        assert set(worker.COMANDOS[comando].params) == {"dry_run"}
        assert hist_fuentes.ADAPTADORES[source_id].startswith("datamaps_ingest.sources.")
    # Ninguno de más: cada `hist-*-sync` nuevo tiene que pasar por aquí.
    sueltos = {c for c in worker.COMANDOS if re.fullmatch(r"hist-.*-sync", c)} - {"hist-ohm-sync"}
    assert sueltos == set(COMANDO_DE.values())


def test_la_migracion_siembra_comandos_e_interpretaciones() -> None:
    sql = _migracion()
    for source_id, comando in COMANDO_DE.items():
        assert f"('{comando}'," in sql
        assert f"('{source_id}'," in sql
    # Y ninguna de las cuatro nace como la de defecto.
    bloque = sql.split("INSERT INTO hist.interpretation (key")[1].split(";")[0]
    assert "true)" not in bloque
    assert bloque.count("false)") == 4


@pytest.mark.parametrize("source_id", sorted(hist_fuentes.ADAPTADORES))
def test_un_adaptador_presente_cumple_el_protocolo(source_id: str) -> None:
    """Cuando exista el módulo: su ficha tiene que ser la de esta fuente. Sin él, no hay nada
    que comprobar todavía (no es un salto: `ADAPTADORES` se comprueba arriba)."""
    modulo = hist_fuentes.ADAPTADORES[source_id]
    if importlib.util.find_spec(modulo) is None:
        return
    ad = hist_fuentes.adaptador(source_id)
    assert ad.FUENTE.source_id == source_id
    assert ad.FUENTE.interpretacion == source_id
    assert ad.FUENTE.esquema not in hist_fuentes.ESQUEMAS_PROHIBIDOS
    assert not ad.FUENTE.prefijo_src.startswith(hist_fuentes.SRC_REF_PROHIBIDOS)
    assert callable(ad.capturar) and callable(ad.normaliza)


def test_el_comando_aparece_en_la_ayuda_con_su_simulacro() -> None:
    r = CliRunner().invoke(main, ["hist-cshapes-sync", "--help"])
    assert r.exit_code == 0, r.output
    assert "--dry-run" in r.output
    assert "--archivo" in r.output
    assert "--permitir-borrado" in r.output


class _ComandoFalso:
    """`hist-*-sync` sin BD: adopta un job (no abre bitácora) y `ejecuta` es la que se le dé."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, ejecuta: Any) -> None:
        @contextmanager
        def conexion() -> Any:
            yield object()

        monkeypatch.setenv("DATAMAPS_JOB_ID", "1")
        monkeypatch.setattr("datamaps_ingest.cli.connection", conexion)
        monkeypatch.setattr(hist_fuentes, "ejecuta", ejecuta)
        monkeypatch.setattr("datamaps_ingest.eje_cartografia.refrescar", lambda *a, **k: {})

    def lanza(self, *args: str) -> Any:
        return CliRunner().invoke(main, ["hist-cshapes-sync", *args])


def test_el_comando_acaba_con_error_si_la_bd_rechaza_lindes(
        monkeypatch: pytest.MonkeyPatch) -> None:
    cmd = _ComandoFalso(monkeypatch, lambda *a, **k: Counter(lindes_nuevas=5,
                                                             lindes_rechazadas_bd=2))
    r = cmd.lanza()
    assert r.exit_code != 0
    assert "2 lindes rechazadas por la BD" in r.output
    assert "el resto se cargó" in r.output


def test_el_comando_sin_rechazos_acaba_bien(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _ComandoFalso(monkeypatch, lambda *a, **k: Counter(lindes_nuevas=5)).lanza()
    assert r.exit_code == 0, r.output


def test_el_freno_es_un_error_del_comando_con_lo_que_habria_pasado(
        monkeypatch: pytest.MonkeyPatch) -> None:
    def frena(*_a: Any, **_k: Any) -> Counter:
        raise hist_fuentes.FrenoDeSeguridad("se borrarían todas", {"lindes_borradas": 7})

    r = _ComandoFalso(monkeypatch, frena).lanza()
    assert r.exit_code != 0
    assert "freno de seguridad: se borrarían todas" in r.output
    assert "lindes_borradas=7" in r.output


def test_el_flag_llega_a_la_carga(monkeypatch: pytest.MonkeyPatch) -> None:
    visto: dict[str, Any] = {}

    def ejecuta(*_a: Any, **k: Any) -> Counter:
        visto.update(k)
        return Counter()

    cmd = _ComandoFalso(monkeypatch, ejecuta)
    assert cmd.lanza().exit_code == 0
    assert visto["permitir_borrado"] is False
    assert cmd.lanza("--permitir-borrado").exit_code == 0
    assert visto["permitir_borrado"] is True


# ── Fechas y vocabularios: antes de escribir ──────────────────────────────────


@pytest.mark.parametrize("texto,orden", [
    ("1850-07-01", (1850, 7, 1)),
    ("0001-01-01", (1, 1, 1)),
    ("0001-12-31 BC", (0, 12, 31)),
    ("0753-04-21 BC", (-752, 4, 21)),
    ("4713-01-01 BC", (-4712, 1, 1)),
    ("1600-02-29", (1600, 2, 29)),
])
def test_orden_fecha_admite_lo_que_admite_postgres(texto: str, orden: tuple) -> None:
    assert hist_fuentes.orden_fecha(texto) == orden


@pytest.mark.parametrize("texto", [
    "0000-01-01", "4714-01-01 BC", "1900-02-29", "1850-13-01", "1850-00-10", "1850-01-32",
    "1850", "1850-1-1", "-0100-01-01", "1850-01-01 AD", "",
])
def test_orden_fecha_rechaza_lo_demas(texto: str) -> None:
    with pytest.raises(ValueError, match="fecha"):
        hist_fuentes.orden_fecha(texto)


def _malo(**kw: Any) -> Lote:
    return Lote(unidades=[_unidad()], lindes=[Linde("A", "cliopatria:1", "fila", b"", **kw)])


@pytest.mark.parametrize("lote,motivo", [
    # El caso de la revisión: una fecha rota parecía una geometría rechazada y borraba la capa.
    (_malo(vigencia=Vigencia("0000-01-01", "0000-01-01", "1900-01-01", "1900-01-01")), "año 0000"),
    (_malo(vigencia=Vigencia("1900-01-01", "1900-01-01", "1800-01-01", "1800-01-01")), "vacía"),
    (_malo(vigencia=Vigencia("1800-01-01", "1800-01-01", "1800-01-01", "1800-01-01")), "vacía"),
    (_malo(vigencia=Vigencia("1810-01-01", "1800-01-01", None, None)), "start_earliest"),
    (_malo(vigencia=Vigencia(None, None, "1810-01-01", "1800-01-01")), "end_earliest"),
    (_malo(vigencia=Vigencia(None, None, None, None, "aprox")), "precision"),
    (_malo(vigencia=VIG, certainty="seguro"), "certainty"),
    (_malo(vigencia=VIG, boundary_kind="borrosa"), "boundary_kind"),
    (_malo(vigencia=VIG, confidence="mucha"), "confidence"),
    (_malo(vigencia=VIG, evidence_kind="oido"), "evidence_kind"),
    (Lote(unidades=[Unidad("A", [Nombre("A")], Vigencia("x", None, None, None))]), "unidad 'A'"),
    (Lote(unidades=[_unidad("A"), _unidad("B")], relaciones=[
        Relacion("A", "B", "vassal_of", "r", Vigencia("0000-01-01", None, None, None))]),
     "relación r"),
    (Lote(informe=[FilaInforme("x", "omitida", "m", start_earliest="0000-01-01")]), "informe"),
    (Lote(informe=[FilaInforme("x", "rara", "m")]), "estado 'rara'"),
    (Lote(informe=[FilaInforme("x", "rechazada")]), "estado 'rechazada'"),
    (Lote(identidad=[EvidenciaIdentidad("A", "wikidata:Q1", "qid_verificado", "t",
                                        vigencia=Vigencia("0000-01-01", None, None, None))]),
     "evidencia de 'A'"),
    (Lote(identidad=[EvidenciaIdentidad("A", "wikidata:Q1", "revision_humana", "t")]), "método"),
    (Lote(identidad=[EvidenciaIdentidad("A", "wikidata:Q1", "nombre_vigencia_iou", "t")]),
     "método"),
    (Lote(identidad=[EvidenciaIdentidad("A", "wikidata:Q1", "qid_verificado", "t",
                                        relacion="igual")]), "relación 'igual'"),
    (Lote(identidad=[EvidenciaIdentidad("A", "Q1", "qid_verificado", "t")]), "destino"),
    (Lote(propuestas=[Propuesta("A", "otra", "m")]), "tipo 'otra'"),
    (Lote(propuestas=[Propuesta("A", "conflicto", " ")]), "motivo"),
])
def test_lo_que_la_bd_no_admitiria_aborta_antes_de_escribir(lote: Lote, motivo: str) -> None:
    with pytest.raises(ValueError, match=motivo):
        hist_fuentes._valida_lote(FUENTE, lote)


def test_una_vigencia_sin_fechas_es_valida() -> None:
    hist_fuentes._valida_lote(FUENTE, _malo(vigencia=Vigencia(None, None, None, None, "unknown")))


def test_una_vigencia_incierta_que_se_cruza_es_valida() -> None:
    """Empieza entre 1830 y 1845 y acaba entre 1835 y 1848: `certain` queda vacío, sin más."""
    hist_fuentes._valida_lote(FUENTE, _malo(
        vigencia=Vigencia("1830-01-01", "1845-01-01", "1835-01-01", "1848-01-01")))


def test_dos_lindes_no_comparten_locator() -> None:
    """Rechazar la primera tumbaba la carga con un KeyError, o se llevaba la afirmación de otra."""
    lote = Lote(unidades=[_unidad()], lindes=[Linde("A", "cliopatria:1", "fila", b"", VIG),
                                              Linde("A", "cliopatria:2", "fila", b"", VIG)])
    with pytest.raises(ValueError, match="locators repetidos en las lindes"):
        hist_fuentes._valida_lote(FUENTE, lote)


@pytest.mark.parametrize("locator", ["cliopatria: unidades", "cliopatria: identidad",
                                     "cliopatria: relaciones", "cliopatria: identidad revisada",
                                     "  "])
def test_el_locator_de_una_linde_no_es_el_de_una_afirmacion_comun(locator: str) -> None:
    lote = Lote(unidades=[_unidad()], lindes=[Linde("A", "cliopatria:1", locator, b"", VIG)])
    with pytest.raises(ValueError, match="vacío o reservado"):
        hist_fuentes._valida_lote(FUENTE, lote)


# ── El freno de seguridad ─────────────────────────────────────────────────────


def _frena(**c: int) -> str | None:
    lote = Lote(lindes=[_linde(src=f"cliopatria:{i}") for i in range(c.pop("total", 0))])
    try:
        hist_fuentes._comprueba_freno(lote, Counter(c))
    except hist_fuentes.FrenoDeSeguridad as exc:
        return str(exc)
    return None


@pytest.mark.parametrize("contadores,salta", [
    ({}, False),
    # Poco, aunque sea mucho en proporción: una fuente pequeña pierde el 50 % con cualquier cosa.
    ({"lindes_previas": 2, "lindes_borradas": 1}, False),
    # Todo, por poco que sea.
    ({"lindes_previas": 2, "lindes_borradas": 2}, True),
    ({"lindes_previas": 2, "lindes_borradas_con_su_unidad": 2}, True),
    ({"unidades_previas": 1, "unidades_borradas": 1}, True),
    ({"total": 1, "lindes_rechazadas_bd": 1}, True),
    # Justo en el umbral no salta: 20 % de 1000 y 5 % de 1000.
    ({"lindes_previas": 1000, "lindes_borradas": 200}, False),
    ({"lindes_previas": 1000, "lindes_borradas": 201}, True),
    ({"lindes_previas": 1000, "lindes_borradas": 100, "lindes_borradas_con_su_unidad": 101}, True),
    ({"unidades_previas": 1000, "unidades_borradas": 201}, True),
    ({"total": 1000, "lindes_rechazadas_bd": 50}, False),
    ({"total": 1000, "lindes_rechazadas_bd": 51}, True),
    # Por debajo del mínimo absoluto, aunque pase del porcentaje.
    ({"lindes_previas": 50, "lindes_borradas": 20}, False),
    ({"lindes_previas": 50, "lindes_borradas": 21}, True),
    ({"total": 50, "lindes_rechazadas_bd": 20}, False),
    ({"total": 50, "lindes_rechazadas_bd": 21}, True),
])
def test_el_freno_salta_por_proporcion_o_si_no_queda_nada(contadores: dict, salta: bool) -> None:
    assert (_frena(**contadores) is not None) is salta


def test_el_freno_dice_que_ha_visto_y_el_flag_lo_quita() -> None:
    assert "2 lindes" in (_frena(lindes_previas=2, lindes_borradas=2) or "")
    c = Counter(lindes_previas=2, lindes_borradas=2)
    hist_fuentes._comprueba_freno(Lote(), c, permitir_borrado=True)
    with pytest.raises(hist_fuentes.FrenoDeSeguridad) as e:
        hist_fuentes._comprueba_freno(Lote(), c)
    assert e.value.contadores["lindes_borradas"] == 2


@pytest.mark.parametrize("lote,vacio", [
    (Lote(version="v"), True),
    (Lote(unidades=[_unidad()]), False),
    (Lote(propuestas=[Propuesta("A", "conflicto", "m")]), False),
    (Lote(extra={"eventos": [1]}), False),  # ChronoAtlas puede traer solo esto
])
def test_que_es_un_lote_vacio(lote: Lote, vacio: bool) -> None:
    assert hist_fuentes._lote_vacio(lote) is vacio


# ── La captura contra el pin ──────────────────────────────────────────────────


def _pines(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *filas: tuple[str, bytes]) -> None:
    ruta = tmp_path / "v.csv"
    ruta.write_text("source_id,version,ref,url,fichero,sha256,bytes,revisado,nota\n" + "".join(
        f"f,1,r,https://x,{n},{hist_fuentes.sha256(b)},,2026-11-04,n\n" for n, b in filas),
        encoding="utf-8")
    monkeypatch.setattr(hist_fuentes, "_CSV_VERSIONES", ruta)


def _captura(contenido: bytes = b"a", **extra: bytes) -> Captura:
    return Captura(contenido, "https://x/a", "text/plain", "txt", hist_fuentes.sha256(contenido),
                   extra={n: Anexo(b, f"https://x/{n}", "text/plain", "txt")
                          for n, b in extra.items()})


def test_la_captura_fijada_pasa(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _pines(monkeypatch, tmp_path, ("a", b"a"))
    hist_fuentes._exige_captura_fijada("f", _captura())


def test_un_contenido_que_no_es_el_fijado_no_pasa(monkeypatch: pytest.MonkeyPatch,
                                                  tmp_path: Path) -> None:
    """Aunque el adaptador se olvide de `exige_sha256`."""
    _pines(monkeypatch, tmp_path, ("a", b"a"))
    with pytest.raises(VersionNoFijada, match="sha256 fijado"):
        hist_fuentes._exige_captura_fijada("f", _captura(b"NO FIJADO"))


def test_un_sha256_que_no_es_el_del_contenido_no_pasa(monkeypatch: pytest.MonkeyPatch,
                                                      tmp_path: Path) -> None:
    _pines(monkeypatch, tmp_path, ("a", b"a"))
    c = _captura()
    c.sha256 = hist_fuentes.sha256(b"otra cosa")
    with pytest.raises(VersionNoFijada, match="dice tener"):
        hist_fuentes._exige_captura_fijada("f", c)


def test_lo_fijado_puede_venir_en_un_anexo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Historical Basemaps y ChronoAtlas fijan un fichero de la captura, no toda."""
    _pines(monkeypatch, tmp_path, ("index.json", b"indice"))
    hist_fuentes._exige_captura_fijada("f", _captura(b"lo demas", **{"index.json": b"indice"}))
    with pytest.raises(VersionNoFijada, match=r"index\.json"):
        hist_fuentes._exige_captura_fijada("f", _captura(b"lo demas", **{"index.json": b"otro"}))


def test_con_varios_ficheros_fijados_tienen_que_estar_todos(monkeypatch: pytest.MonkeyPatch,
                                                            tmp_path: Path) -> None:
    _pines(monkeypatch, tmp_path, ("a", b"a"), ("b", b"b"))
    hist_fuentes._exige_captura_fijada("f", _captura(b"a", b=b"b"))
    with pytest.raises(VersionNoFijada, match="no trae b"):
        hist_fuentes._exige_captura_fijada("f", _captura(b"a"))


def test_una_fuente_sin_fijar_no_pasa(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _pines(monkeypatch, tmp_path, ("a", b"a"))
    with pytest.raises(VersionNoFijada, match="sin versión fijada"):
        hist_fuentes._exige_captura_fijada("otra", _captura())


# ── El catálogo de decisiones humanas ─────────────────────────────────────────

CABECERA_IDENTIDAD = "fuente,unidad,destino,relacion,desde,hasta,nota,revisor,fecha\n"
FILA_IDENTIDAD = "cliopatria,A,wikidata:Q1,misma,1800-01-01,0100-01-01 BC,n,alguien,2026-11-04\n"


def _identidad(tmp_path: Path, cuerpo: str, cabecera: str = CABECERA_IDENTIDAD) -> Path:
    ruta = tmp_path / "i.csv"
    ruta.write_text("# comentario\n" + cabecera + cuerpo, encoding="utf-8")
    return ruta


def test_el_catalogo_real_nace_vacio_y_con_su_cabecera() -> None:
    assert hist_fuentes.identidad_revisada() == []


def test_una_decision_se_lee_con_sus_campos(tmp_path: Path) -> None:
    fila = "cliopatria,A,wikidata:Q1,misma,0500-01-01 BC,1800-01-01,n,alguien,2026-11-04\n"
    assert hist_fuentes.identidad_revisada(_identidad(tmp_path, fila)) == [
        hist_fuentes.DecisionIdentidad("cliopatria", "A", "wikidata:Q1", "misma", "0500-01-01 BC",
                                       "1800-01-01", "n", "alguien", "2026-11-04")]
    fila = "cshapes_2_0,710,ohm_relation:9,parte_de,,,n,alguien,2026-11-04\n"
    d = hist_fuentes.identidad_revisada(_identidad(tmp_path, fila))[0]
    assert (d.desde, d.hasta, d.destino) == (None, None, "ohm_relation:9")


@pytest.mark.parametrize("fila,motivo", [
    ("otra,A,wikidata:Q1,misma,,,n,r,2026-11-04\n", "fuente desconocida"),
    (",A,wikidata:Q1,misma,,,n,r,2026-11-04\n", "fuente desconocida"),
    ("cliopatria,,wikidata:Q1,misma,,,n,r,2026-11-04\n", "obligatorios"),
    ("cliopatria,A,wikidata:Q1,misma,,,,r,2026-11-04\n", "obligatorios"),
    ("cliopatria,A,wikidata:Q1,misma,,,n,,2026-11-04\n", "obligatorios"),
    # Es de lo que va este catálogo: un uuid no sobrevive a una reingesta.
    ("cliopatria,A,8d4f35dc-9499-4537-8f2a-ede73eb0c2c0,misma,,,n,r,2026-11-04\n", "no un uuid"),
    ("cliopatria,A,Q1,misma,,,n,r,2026-11-04\n", "destino"),
    ("cliopatria,A,wikidata:Q1,igual,,,n,r,2026-11-04\n", "relación"),
    ("cliopatria,A,wikidata:Q1,misma,0000-01-01,,n,r,2026-11-04\n", "año 0000"),
    ("cliopatria,A,wikidata:Q1,misma,1900-01-01,1800-01-01,n,r,2026-11-04\n", "vacía"),
    ("cliopatria,A,wikidata:Q1,misma,,,n,r,ayer\n", "Invalid isoformat"),
    ("cliopatria,A,wikidata:Q1,misma,,,n,r,2026-11-04\n" * 2, "repetida"),
])
def test_una_decision_mal_escrita_aborta(tmp_path: Path, fila: str, motivo: str) -> None:
    with pytest.raises(ValueError, match=motivo):
        hist_fuentes.identidad_revisada(_identidad(tmp_path, fila))


def test_una_cabecera_distinta_aborta(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cabecera"):
        hist_fuentes.identidad_revisada(_identidad(tmp_path, "", "fuente,unidad\n"))


def test_catalog_validate_mira_el_catalogo_de_identidad(tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    r = CliRunner().invoke(main, ["catalog-validate"])
    assert r.exit_code == 0, r.output
    assert "Identidad revisada: 0 decisiones" in r.output
    monkeypatch.setattr(hist_fuentes, "_CSV_IDENTIDAD", _identidad(tmp_path, "x,,,,,,,,\n"))
    r = CliRunner().invoke(main, ["catalog-validate"])
    assert r.exit_code != 0
    assert "fuente desconocida" in r.output


# ── Identidad, en puro ────────────────────────────────────────────────────────


def _t(ini: int | None, fin: int | None) -> Any:
    return hist_fuentes._Tramo(ini, fin, None if ini is None else f"i{ini}",
                               None if fin is None else f"f{fin}")


def test_un_tramo_se_corta_conservando_el_texto_de_su_extremo() -> None:
    assert _t(0, 10).corta(_t(5, 20)) == _t(5, 10)
    assert _t(0, None).corta(_t(5, 20)) == _t(5, 20)
    assert _t(None, None).corta(_t(5, 20)) == _t(5, 20)
    assert _t(5, 20).corta(_t(None, None)) == _t(5, 20)


def test_un_tramo_sabe_si_esta_vacio_y_cuanto_dura() -> None:
    assert _t(0, 10).corta(_t(10, 20)).vacio  # el final es exclusivo
    assert not _t(0, 11).corta(_t(10, 20)).vacio
    assert hist_fuentes._VACIO.vacio
    assert not _t(0, 10).solapa(hist_fuentes._VACIO)
    assert _t(0, 10).dias() == 10
    assert _t(None, 10).dias() is None
    assert _t(0, None).dias() == hist_fuentes._DIA_HORIZONTE


U1 = "11111111-1111-1111-1111-111111111111"
U2 = "22222222-2222-2222-2222-222222222222"


def test_los_candidatos_guardan_su_referencia_estable() -> None:
    por_codigo = {"wikidata:Q1": [U1], "ohm_relation:7": [U1], "ohm_relation:8": [U2]}
    filas, clave = hist_fuentes._candidatos_estables([U2, "Q1"], por_codigo)
    assert filas == [{"polity_id": U2, "ref": "ohm_relation:8"},
                     {"polity_id": U1, "ref": "wikidata:Q1"}]
    assert clave == "ohm_relation:8 wikidata:Q1"
    # Por uuid o por referencia, la misma polity es la misma duda.
    assert hist_fuentes._candidatos_estables([U1], por_codigo)[1] == "wikidata:Q1"


def test_dos_polities_con_el_mismo_qid_no_se_confunden() -> None:
    por_codigo = {"wikidata:Q1": [U1, U2], "ohm_relation:8": [U2]}
    filas, clave = hist_fuentes._candidatos_estables([U1, U2], por_codigo)
    assert {(x["polity_id"], x["ref"]) for x in filas} == {(U1, "wikidata:Q1"),
                                                            (U2, "ohm_relation:8")}
    assert clave == "ohm_relation:8 wikidata:Q1"
    # Un QID que resuelve a dos: se sabe la referencia, no cuál de ellas es.
    assert hist_fuentes._candidatos_estables(["wikidata:Q1"], por_codigo)[0] == [
        {"polity_id": None, "ref": "wikidata:Q1"}]


def test_sin_referencia_se_usa_lo_que_haya() -> None:
    assert hist_fuentes._candidatos_estables([U1], {}) == (
        [{"polity_id": U1, "ref": None}], U1)
    assert hist_fuentes._candidatos_estables(["lo que dijo"], {}) == (
        [{"polity_id": None, "ref": "lo que dijo"}], "lo que dijo")
    assert hist_fuentes._candidatos_estables([], {}) == ([], "")


def test_una_candidata_contradice_lo_humano_solo_si_habla_de_lo_mismo() -> None:
    humana = hist_fuentes._Humana("D1", "misma", _t(0, 10))
    c = hist_fuentes._contradice
    assert c([humana], "D1", "dependencia_de", _t(50, 60))    # mismo destino
    assert c([humana], "D2", "misma", _t(5, 15))              # otro `misma` en ese tiempo
    assert not c([humana], "D2", "misma", _t(10, 20))         # otro `misma` en otro tiempo
    assert not c([humana], "D2", "parte_de", _t(5, 15))       # otra relación con otro destino
    assert not c([], "D1", "misma", _t(0, 10))
