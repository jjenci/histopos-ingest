"""CShapes 2.0: adaptador puro, sin red ni BD, y al final la carga de verdad contra Postgres.

Lo de BD se salta sin `DATAMAPS_TEST_DB` y, como `test_hist_fuentes_db.py`, corre en una sola
transacción que acaba en ROLLBACK: no deja rastro, ni aunque se mate a medias. `carga()` hace
`commit()`/`rollback()`, y `_Conexion` los convierte en savepoints.

El fixture es un recorte real, con su licencia en `fixtures/cshapes/README.md`.
"""
from __future__ import annotations

import io
import json
import lzma
import os
import tarfile
from collections import Counter
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest
import shapely
from shapely import wkb

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import Anexo, Captura, Lote, VersionNoFijada
from datamaps_ingest.sources import cshapes as cs

FIXTURES = Path(__file__).parent / "fixtures" / "cshapes"
DSN = os.environ.get("DATAMAPS_TEST_DB")
con_bd = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DB (integracion con BD)")

CAJA = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}
#: Un lazo: se corta a sí mismo. `make_valid` lo arregla.
LAZO = {"type": "Polygon", "coordinates": [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]]}


# ── Materiales ────────────────────────────────────────────────────────────────


def geojson_mini() -> dict[str, Any]:
    return json.loads((FIXTURES / "mini.geojson").read_text(encoding="utf-8"))


def topo_mini() -> dict[str, Any]:
    return json.loads((FIXTURES / "mini_topojson.json").read_text(encoding="utf-8"))


def paquete(topo: dict[str, Any] | None, ruta: str = cs.ENTRADA_TOPOJSON) -> bytes:
    """Un `.tar.gz` como el del paquete R: un TopoJSON comprimido con xz en esa ruta."""
    datos = lzma.compress(json.dumps(topo if topo is not None else topo_mini()).encode())
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        info = tarfile.TarInfo(ruta)
        info.size = len(datos)
        tar.addfile(info, io.BytesIO(datos))
    return out.getvalue()


def captura(gj: dict[str, Any] | None = None, topo: dict[str, Any] | None = None) -> Captura:
    bruto = json.dumps(gj if gj is not None else geojson_mini()).encode()
    return Captura(bruto, "https://icr.ethz.ch/data/cshapes/CShapes-2.0.geojson",
                   "application/geo+json", "geojson", hf.sha256(bruto),
                   extra={cs.ANEXO_PAQUETE: Anexo(paquete(topo), "https://x/cshapes_2.0.tar.gz",
                                                  "application/gzip", "tar.gz")})


def feature(gwcode: Any, ini: tuple[int, int, int], fin: tuple[int, int, int], *,
            nombre: str = "Prueba", geom: Any = None, **props: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": CAJA if geom is None else geom,
            "properties": {"gwcode": gwcode, "cntry_name": nombre, "area": 1, "capname": "C",
                           "caplong": 1.0, "caplat": 1.0, "gwsyear": ini[0], "gwsmonth": ini[1],
                           "gwsday": ini[2], "gweyear": fin[0], "gwemonth": fin[1],
                           "gweday": fin[2], **props}}


def atributo(gwcode: int, ini: str, fin: str, status: str = "independent", owner: Any = None,
             b_def: int = 1) -> dict[str, Any]:
    return {"type": "Polygon", "arcs": [], "properties": {
        "gwcode": gwcode, "start": ini, "end": fin, "status": status,
        "owner": str(gwcode if owner is None else owner), "b_def": b_def}}


def sintetico(*filas: tuple[dict[str, Any], dict[str, Any] | None]) -> Captura:
    """Una captura con solo estas filas: (feature, su atributo en el paquete o None)."""
    return captura(
        {"type": "FeatureCollection", "features": [f for f, _ in filas]},
        {"type": "Topology", "arcs": [], "objects": {"cshapes_2_gw": {
            "type": "GeometryCollection", "geometries": [a for _, a in filas if a]}}})


def uno_solo(**kw: Any) -> Lote:
    return cs.normaliza(sintetico((feature(99, (1950, 3, 4), (1960, 5, 6), **kw),
                                   atributo(99, "1950-03-04", "1960-05-06"))))


@pytest.fixture(scope="module")
def mini() -> Lote:
    return cs.normaliza(captura())


def linde(lote: Lote, gw: str, ini: str) -> hf.Linde:
    return next(x for x in lote.lindes if x.src_ref == f"cshapes:{gw}:{ini}")


def informe(lote: Lote, locator: str) -> hf.FilaInforme:
    return next(i for i in lote.informe if i.locator == locator)


# ── La ficha ──────────────────────────────────────────────────────────────────


def test_el_fixture_lleva_su_licencia_y_su_atribucion() -> None:
    texto = (FIXTURES / "README.md").read_text(encoding="utf-8")
    assert "CC BY-NC-SA 4.0" in texto
    assert "Schvitz" in texto and "Journal" in texto and "GPL (>= 2)" in texto


def test_la_ficha_cumple_las_reglas_de_la_160() -> None:
    f = cs.FUENTE
    assert (f.source_id, f.interpretacion, f.esquema) == ("cshapes_2_0", "cshapes_2_0",
                                                          "cshapes_gw")
    assert f.licencia_spdx == "CC-BY-NC-SA-4.0"
    assert f.prefijo_src == "cshapes:"
    # La de la semilla de la 160; lo que se enseña tras cargar es `Lote.atribucion`.
    assert "Schvitz et al. 2022, Journal of Conflict Resolution" in f.atribucion
    assert "Mapping The International System" in f.nota and "10.1177/00220027211013563" in f.nota
    # La ambigüedad de las columnas del paquete.
    assert "GPL (>= 2)" in f.nota and "status, owner y b_def" in f.nota


def test_lo_que_se_ensena_lleva_la_cita_y_dice_que_esta_modificado(mini: Lote) -> None:
    # El rótulo literal del encargo, que cabe sobre el mapa, y el resto en el aviso.
    assert mini.atribucion == ("CShapes 2.0 (Schvitz et al. 2022, Journal of Conflict Resolution), "
                               "CC BY-NC-SA 4.0, uso no comercial")
    assert "Mapping The International System, 1886-2017" in mini.aviso
    assert "Journal of Conflict Resolution 66(1): 144–61" in mini.aviso
    assert "10.1177/00220027211013563" in mini.aviso
    assert "CC BY-NC-SA 4.0" in mini.aviso and "no comercial" in mini.aviso
    assert "Modificado: geometría reparada" in mini.aviso


def test_los_dos_ficheros_estan_fijados_y_el_primero_es_el_geojson() -> None:
    assert hf.pin("cshapes_2_0").fichero == cs.FICHERO_GEOJSON  # lo que mira el vigilante
    p = hf.pin("cshapes_2_0", cs.FICHERO_PAQUETE)
    assert p.sha256.startswith("7a269742") and p.bytes == 4179806
    assert p.url.startswith("https://cran.r-project.org/")


def test_el_lote_pasa_las_validaciones_de_la_tuberia(mini: Lote) -> None:
    hf._valida_lote(cs.FUENTE, mini)
    assert mini.version == "2.0"
    assert mini.aviso == cs.AVISO
    assert mini.version_ref["paquete_r_entrada"] == cs.ENTRADA_TOPOJSON
    assert {u.kind for u in mini.unidades} == {"dataset_unit"}


# ── Fechas ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("cadena", "dia"), [
    ("31.12.1885 23:00:00", date(1886, 1, 1)),   # invierno: CET
    ("01.01.1959 23:00:00", date(1959, 1, 2)),
    ("13.08.1960 23:00:00", date(1960, 8, 14)),  # verano sin horario de verano en Suiza
    ("30.06.1981 22:00:00", date(1981, 7, 1)),   # verano desde 1981: CEST
    ("28.02.2000 23:00:00", date(2000, 2, 29)),  # bisiesto
])
def test_una_cadena_desfasada_es_el_dia_siguiente(cadena: str, dia: date) -> None:
    assert cs.dia_de_cadena(cadena) == dia


@pytest.mark.parametrize("cadena", ["01.01.1959 12:00:00", "1959-01-01", "", "32.01.1959 23:00:00"])
def test_una_cadena_con_otra_forma_no_se_adivina(cadena: str) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - lo que importa es que no da una fecha
        cs.dia_de_cadena(cadena)


def test_el_primer_dia_sale_de_las_columnas_y_no_de_la_cadena(mini: Lote) -> None:
    """«31.12.1885 23:00:00» es 1886: leer la cadena daría una fecha antes de los datos."""
    x = linde(mini, "51", "1886-01-01")
    assert x.vigencia.start_earliest == "1886-01-01"
    assert mini.contadores["cadenas_desfasadas_corregidas"] == 2 * len(mini.lindes)
    assert mini.contadores["cadenas_incoherentes"] == 0


def test_una_cadena_que_contradice_las_columnas_se_dice_y_no_tumba_la_fila() -> None:
    lote = uno_solo(gwsdate="03.03.1950 23:00:00", gwedate="01.01.1999 23:00:00")
    assert lote.contadores["cadenas_incoherentes"] == 1
    assert lote.contadores["cadenas_desfasadas_corregidas"] == 1
    assert lote.lindes[0].vigencia.end_latest == "1960-05-07"
    assert "gwedate='01.01.1999 23:00:00'" in lote.lindes[0].nota
    assert lote.informe[0].detalle["cadenas_incoherentes"]


def test_el_final_es_exclusivo(mini: Lote) -> None:
    x = linde(mini, "51", "1886-01-01")  # último día 1962-08-05
    assert x.vigencia.puntos() == ("1886-01-01", "1886-01-01", "1962-08-06", "1962-08-06")
    assert x.vigencia.precision == "day"


def test_dos_filas_seguidas_no_dejan_ni_hueco_ni_solape(mini: Lote) -> None:
    a, b = linde(mini, "51", "1886-01-01"), linde(mini, "51", "1962-08-06")
    assert a.vigencia.end_latest == b.vigencia.start_earliest


@pytest.mark.parametrize(("fin", "esperado"), [
    ((1960, 12, 31), "1961-01-01"),  # cambia de año
    ((1960, 2, 29), "1960-03-01"),   # bisiesto
    ((1961, 2, 28), "1961-03-01"),
    ((1960, 4, 30), "1960-05-01"),
])
def test_el_dia_siguiente_al_ultimo(fin: tuple[int, int, int], esperado: str) -> None:
    f = f"{fin[0]}-{fin[1]:02d}-{fin[2]:02d}"
    lote = cs.normaliza(sintetico((feature(99, (1950, 3, 4), fin),
                                   atributo(99, "1950-03-04", f))))
    assert lote.lindes[0].vigencia.end_latest == esperado


def test_el_borde_de_los_datos_no_es_ni_fundacion_ni_final(mini: Lote) -> None:
    x = linde(mini, "51", "1962-08-06")  # hasta 2019-12-31
    # La linde se cierra ahí: pintar el mapa de 2019 en 2025 sería atribuírselo a CShapes.
    assert x.vigencia.puntos()[2:] == ("2020-01-01", "2020-01-01")
    assert "final de los datos" in x.nota
    u = next(u for u in mini.unidades if u.clave == "51")
    # La unidad, no: que los datos acaben no dice que Jamaica acabe.
    assert u.vigencia.puntos() == ("1886-01-01", "1886-01-01", "2020-01-01", None)
    assert "principio de los datos" in linde(mini, "51", "1886-01-01").nota
    # Sin duda de precisión: el 1886-01-01 es un 1 de enero, pero sabemos por qué.
    assert linde(mini, "51", "1886-01-01").vigencia.start_latest == "1886-01-01"
    assert mini.contadores["inicios_en_el_borde_de_los_datos"] > 0


def test_una_unidad_que_ya_no_llega_al_final_se_cierra() -> None:
    u = next(u for u in cs.normaliza(captura()).unidades if u.clave == "3461")
    assert u.vigencia.puntos() == ("1886-01-01", "1886-01-01", "1908-10-07", "1908-10-07")


def test_un_1_de_enero_puede_ser_precision_de_anio(mini: Lote) -> None:
    x = linde(mini, "710", "1899-01-01")
    v = x.vigencia
    # `possible`, lo que se pinta, no cambia; `certain` se estrecha.
    assert (v.start_earliest, v.start_latest) == ("1899-01-01", "1899-12-31")
    assert v.precision == "day"
    assert "Inicio: precisión quizá de año" in x.nota
    loc = "gwcode 710, del 1899-01-01 al 1912-12-31"
    assert informe(mini, loc).detalle["precision_inicio"] == "year"


def test_un_dia_1_puede_ser_precision_de_mes(mini: Lote) -> None:
    x = linde(mini, "851", "1963-05-01")
    assert x.vigencia.start_latest == "1963-05-31"
    assert "Inicio: precisión quizá de mes" in x.nota


def test_el_inicio_tardio_no_pasa_del_ultimo_dia_de_la_fila() -> None:
    """Rusia, 1991-12-01 a 1991-12-20: sin esto, `certain` quedaba vacío."""
    lote = cs.normaliza(captura())
    v = linde(lote, "365", "1991-12-01").vigencia
    assert (v.start_latest, v.end_earliest) == ("1991-12-20", "1991-12-21")


def test_el_final_que_cae_en_dia_1_solo_lo_dice_la_nota(mini: Lote) -> None:
    """Ampliarlo solaparía la fila siguiente, y lo que se pinta dependería del desempate."""
    x = linde(mini, "710", "1899-01-01")  # último día 1912-12-31
    assert x.vigencia.puntos()[2:] == ("1913-01-01", "1913-01-01")
    assert "Final: precisión quizá de año" in x.nota
    assert "Final: precisión quizá de mes" in linde(mini, "291", "1919-06-28").nota


def dos_filas(primera: tuple[tuple[int, int, int], tuple[int, int, int]],
              segunda: tuple[tuple[int, int, int], tuple[int, int, int]]) -> Lote:
    def f(par: tuple[tuple[int, int, int], tuple[int, int, int]]) -> tuple[dict, dict]:
        ini, fin = par
        return (feature(815, ini, fin), atributo(815, date(*ini).isoformat(),
                                                 date(*fin).isoformat()))
    return cs.normaliza(sintetico(f(primera), f(segunda)))


def test_un_ultimo_dia_que_es_1_de_enero_tambien_es_duda() -> None:
    """Vietnam, 1887-06-01 a 1893-01-01: el día por defecto es el último, no el siguiente."""
    lote = dos_filas(((1887, 6, 1), (1893, 1, 1)), ((1893, 1, 2), (1900, 3, 5)))
    x = linde(lote, "815", "1887-06-01")
    assert "Final: precisión quizá de año; su último día" in x.nota
    # Los cuatro puntos no cambian: ampliarlo solaparía la fila siguiente.
    assert x.vigencia.puntos()[2:] == ("1893-01-02", "1893-01-02")
    assert informe(lote, x.locator).detalle["precision_final"] == "year"
    assert lote.contadores["finales_quiza_year"] == 1


def test_un_ultimo_dia_que_es_dia_1_del_mes_tambien_es_duda() -> None:
    """Estonia acaba el 1940-06-01; la ocupación soviética fue a mediados de junio."""
    lote = uno_solo_fechas((1918, 11, 11), (1940, 6, 1))
    x = lote.lindes[0]
    assert "Final: precisión quizá de mes; su último día" in x.nota
    assert lote.informe[0].detalle["precision_final"] == "month"


def uno_solo_fechas(ini: tuple[int, int, int], fin: tuple[int, int, int]) -> Lote:
    return cs.normaliza(sintetico((feature(366, ini, fin),
                                   atributo(366, date(*ini).isoformat(), date(*fin).isoformat()))))


def test_la_fila_siguiente_a_un_ultimo_dia_por_defecto_lleva_la_misma_duda() -> None:
    lote = dos_filas(((1887, 6, 1), (1893, 1, 1)), ((1893, 1, 2), (1900, 3, 5)))
    x = linde(lote, "815", "1893-01-02")
    assert "Inicio: precisión quizá de año; empieza justo después" in x.nota
    # Como cualquier inicio con duda: `possible` no cambia y `certain` se estrecha.
    assert (x.vigencia.start_earliest, x.vigencia.start_latest) == ("1893-01-02", "1893-12-31")
    assert informe(lote, x.locator).detalle["precision_inicio"] == "year"


def test_un_dia_2_sin_ese_corte_no_tiene_duda() -> None:
    # Hay un hueco entre las dos filas: el día 1 no es de esta.
    lote = dos_filas(((1887, 6, 1), (1893, 1, 1)), ((1893, 2, 2), (1900, 3, 5)))
    x = linde(lote, "815", "1893-02-02")
    assert "Inicio" not in x.nota and x.vigencia.start_latest == "1893-02-02"
    # Y la fila anterior de OTRA unidad no cuenta.
    lote = cs.normaliza(sintetico(
        (feature(815, (1887, 6, 1), (1893, 1, 1)), atributo(815, "1887-06-01", "1893-01-01")),
        (feature(816, (1893, 1, 2), (1900, 3, 5)), atributo(816, "1893-01-02", "1900-03-05"))))
    assert "Inicio" not in linde(lote, "816", "1893-01-02").nota


def test_un_dia_cualquiera_no_tiene_duda(mini: Lote) -> None:
    x = linde(mini, "851", "1949-12-29")
    assert x.vigencia.start_latest == "1949-12-29"
    assert "precisión quizá" not in x.nota


@pytest.mark.parametrize("anio", [0, -1, -752])
def test_el_anio_0_y_antes_de_cristo_son_una_fila_rota(anio: int) -> None:
    """CShapes empieza en 1886: un año así no es una fecha antigua, es una fila que no se lee."""
    lote = cs.normaliza(sintetico((feature(99, (anio, 1, 1), (1960, 1, 1)), None)))
    assert lote.lindes == []
    assert lote.informe[0].estado == "omitida"
    assert lote.informe[0].motivo == cs.MOTIVO_FECHA


# ── Filas que no entran ───────────────────────────────────────────────────────


def test_las_filas_omitidas_llevan_su_motivo() -> None:
    bueno = (feature(9, (1950, 1, 2), (1950, 2, 2)), atributo(9, "1950-01-02", "1950-02-02"))
    lote = cs.normaliza(sintetico(
        bueno,
        (feature(None, (1950, 1, 2), (1950, 2, 2), nombre="Sin código"), None),
        (feature(True, (1950, 1, 2), (1950, 2, 2)), None),
        (feature(11, (1950, 1, 2), (1950, 2, 2), nombre="  "), None),
        (feature(12, (1950, 2, 30), (1950, 3, 3)), None),
        (feature(13, (1950, 5, 2), (1950, 3, 3)), None),
        bueno,  # repetida
    ))
    assert [x.src_ref for x in lote.lindes] == ["cshapes:9:1950-01-02"]
    assert sorted(i.motivo for i in lote.informe if i.estado == "omitida") == sorted(
        [cs.MOTIVO_SIN_GWCODE, cs.MOTIVO_SIN_GWCODE, cs.MOTIVO_SIN_NOMBRE, cs.MOTIVO_FECHA,
         cs.MOTIVO_FECHAS_AL_REVES, cs.MOTIVO_REPETIDA])
    assert lote.contadores[f"filas_omitidas:{cs.MOTIVO_SIN_GWCODE}"] == 2
    assert lote.contadores["filas_leidas"] == 7
    hf._valida_lote(cs.FUENTE, lote)  # con locators únicos, también la repetida


@pytest.mark.parametrize(("fila", "motivo"), [
    (feature(11, (1950, 1, 2), (1950, 2, 2), nombre="  "), cs.MOTIVO_SIN_NOMBRE),
    (feature(11, (1950, 2, 30), (1950, 2, 2)), cs.MOTIVO_FECHA),
    (feature(11, (1950, 5, 2), (1950, 2, 2)), cs.MOTIVO_FECHAS_AL_REVES),
])
def test_una_omitida_con_su_fila_en_el_paquete_no_aborta(fila: dict, motivo: str) -> None:
    """Son ficheros separados: lo normal es que el paquete conserve la fila rota del GeoJSON."""
    ini, fin = "1950-05-02" if motivo == cs.MOTIVO_FECHAS_AL_REVES else "1950-01-02", "1950-02-02"
    lote = cs.normaliza(sintetico(
        (feature(9, (1950, 1, 2), (1950, 2, 2)), atributo(9, "1950-01-02", "1950-02-02")),
        (fila, atributo(11, ini, fin))))
    assert [x.src_ref for x in lote.lindes] == ["cshapes:9:1950-01-02"]
    assert [i.motivo for i in lote.informe if i.estado == "omitida"] == [motivo]


def test_una_fila_sin_fecha_solo_disculpa_a_una_de_su_gwcode() -> None:
    with pytest.raises(ValueError, match="1 filas del paquete sin geometría"):
        cs.normaliza(sintetico(
            (feature(11, (1950, 2, 30), (1950, 2, 2)), atributo(11, "1950-01-02", "1950-02-02")),
            (feature(9, (1950, 1, 2), (1950, 2, 2)), atributo(11, "1951-01-02", "1951-02-02")),
            (feature(9, (1960, 1, 2), (1960, 2, 2)), atributo(9, "1960-01-02", "1960-02-02")),
        ))


def test_una_fila_sin_gwcode_no_se_puede_emparejar_y_se_dice() -> None:
    with pytest.raises(ValueError, match="1 filas del GeoJSON sin gwcode"):
        cs.normaliza(sintetico(
            (feature(None, (1950, 1, 2), (1950, 2, 2)), atributo(11, "1950-01-02", "1950-02-02"))))


def test_una_geometria_invalida_se_repara_y_se_cuenta() -> None:
    lote = uno_solo(geom=LAZO)
    assert lote.contadores["geometrias_reparadas"] == 1
    g = wkb.loads(lote.lindes[0].geom)
    assert g.is_valid and g.geom_type == "MultiPolygon" and shapely.get_srid(g) == 4326
    assert g.area > 0


def test_una_geometria_valida_no_cuenta_como_reparada() -> None:
    assert uno_solo().contadores["geometrias_reparadas"] == 0


@pytest.mark.parametrize(("geom", "motivo"), [
    ({"type": "Polygon", "coordinates": []}, hf.MOTIVO_GEOM_VACIA),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 0], [0, 0]]]}, hf.MOTIVO_GEOM_VACIA),
    ({"type": "Polygon", "coordinates": [[[500, 0], [501, 0], [501, 1], [500, 0]]]},
     hf.MOTIVO_GEOM_ROTA),
])
def test_una_geometria_inservible_rechaza_su_fila_y_nada_mas(geom: Any, motivo: str) -> None:
    lote = cs.normaliza(sintetico(
        (feature(9, (1950, 1, 2), (1950, 2, 2), geom=geom),
         atributo(9, "1950-01-02", "1950-02-02", "colony", 8)),
        (feature(9, (1950, 2, 3), (1950, 3, 2)), atributo(9, "1950-02-03", "1950-03-02")),
        (feature(8, (1950, 2, 3), (1950, 3, 2)), atributo(8, "1950-02-03", "1950-03-02")),
    ))
    assert [x.src_ref for x in lote.lindes] == ["cshapes:8:1950-02-03", "cshapes:9:1950-02-03"]
    fila = informe(lote, "gwcode 9, del 1950-01-02 al 1950-02-02")
    assert fila.estado == "rechazada" and fila.motivo.startswith(motivo)
    # Lo que afirmaba esa fila no entra por otro lado.
    assert lote.relaciones == []
    assert next(u for u in lote.unidades if u.clave == "9").vigencia.start_earliest == "1950-02-03"


def test_una_unidad_sin_ninguna_fila_buena_no_se_crea() -> None:
    lote = cs.normaliza(sintetico(
        (feature(9, (1950, 1, 2), (1950, 2, 2), geom={"type": "Polygon", "coordinates": []}),
         atributo(9, "1950-01-02", "1950-02-02")),
        (feature(8, (1950, 1, 2), (1950, 2, 2)),
         atributo(8, "1950-01-02", "1950-02-02", "colony", 9)),
    ))
    assert [u.clave for u in lote.unidades] == ["8"]
    # Y su colonia no apunta a una unidad que no está: `_valida_lote` abortaría.
    assert lote.relaciones == []
    assert lote.contadores["sin_relacion:owner_9_status_colony"] == 1
    hf._valida_lote(cs.FUENTE, lote)


# ── El paquete R ──────────────────────────────────────────────────────────────


def test_una_fila_sin_atributos_aborta() -> None:
    gj = geojson_mini()
    gj["features"].append(feature(99, (1950, 1, 2), (1950, 2, 2)))
    with pytest.raises(ValueError, match="no son de la misma versión"):
        cs.normaliza(captura(gj))


def test_una_fila_del_paquete_sin_geometria_aborta() -> None:
    topo = topo_mini()
    topo["objects"]["cshapes_2_gw"]["geometries"].append(atributo(99, "1950-01-02", "1950-02-02"))
    with pytest.raises(ValueError, match="1 filas del paquete sin geometría"):
        cs.normaliza(captura(topo=topo))


def test_sin_el_paquete_no_se_normaliza() -> None:
    k = captura()
    k.extra = {}
    with pytest.raises(ValueError, match="no trae el paquete R"):
        cs.normaliza(k)


@pytest.mark.parametrize("contenido", [b"esto no es un tar", paquete(None, ruta="otra/ruta.xz")])
def test_un_paquete_que_no_se_lee_aborta(contenido: bytes) -> None:
    k = captura()
    k.extra = {cs.ANEXO_PAQUETE: Anexo(contenido, "https://x", "application/gzip", "tar.gz")}
    with pytest.raises(ValueError, match="no se puede leer"):
        cs.normaliza(k)


# ── La captura ────────────────────────────────────────────────────────────────


GEO, PKG = b"el geojson", b"el paquete"


def fija(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    csv = tmp_path / "v.csv"
    csv.write_text(
        "source_id,version,ref,url,fichero,sha256,bytes,revisado,nota\n"
        f"cshapes_2_0,2.0,,https://x/g,{cs.FICHERO_GEOJSON},{hf.sha256(GEO)},,2026-11-04,n\n"
        f"cshapes_2_0,2.0,,https://x/p,{cs.FICHERO_PAQUETE},{hf.sha256(PKG)},,2026-11-04,n\n",
        encoding="utf-8")
    monkeypatch.setattr(hf, "_CSV_VERSIONES", csv)
    geo, pkg = tmp_path / "g.geojson", tmp_path / "p.tar.gz"
    geo.write_bytes(GEO)
    pkg.write_bytes(PKG)
    return geo, pkg


class SesionProhibida:
    def get(self, url: str) -> Any:
        raise AssertionError(f"no debía bajar nada: {url}")


class Respuesta:
    def __init__(self, content: bytes, status: int = 200) -> None:
        self.content, self.status, self.headers = content, status, {}


def test_con_archivo_no_baja_nada(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    geo, pkg = fija(monkeypatch, tmp_path)
    k = cs.capturar(SesionProhibida(), geo, [pkg])
    assert k.contenido == GEO and k.sha256 == hf.sha256(GEO)
    assert k.extra[cs.ANEXO_PAQUETE].contenido == PKG
    assert k.extra[cs.ANEXO_PAQUETE].extension == "tar.gz"
    hf._exige_captura_fijada("cshapes_2_0", k)


def test_archivo_sin_extra_no_va_a_buscar_el_paquete(monkeypatch: pytest.MonkeyPatch,
                                                     tmp_path: Path) -> None:
    geo, _ = fija(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="--archivo-extra"):
        cs.capturar(SesionProhibida(), geo)


def test_descarga_los_dos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fija(monkeypatch, tmp_path)

    class Sesion:
        def get(self, url: str) -> Respuesta:
            return Respuesta({"https://x/g": GEO, "https://x/p": PKG}[url])

    k = cs.capturar(Sesion(), None)
    assert (k.url, k.http_status) == ("https://x/g", 200)
    assert k.extra[cs.ANEXO_PAQUETE].url == "https://x/p"


def test_otro_sha256_no_se_ingiere(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    geo, pkg = fija(monkeypatch, tmp_path)
    otro = tmp_path / "otro"
    otro.write_bytes(b"otros datos")
    with pytest.raises(VersionNoFijada):
        cs.capturar(SesionProhibida(), otro, [pkg])
    with pytest.raises(VersionNoFijada, match="ningún --archivo-extra"):
        cs.capturar(SesionProhibida(), geo, [otro])


def test_un_http_que_no_es_200_no_pasa(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fija(monkeypatch, tmp_path)

    class Sesion:
        def get(self, _url: str) -> Respuesta:
            return Respuesta(b"", 304)

    with pytest.raises(ValueError, match="HTTP 304"):
        cs.capturar(Sesion(), None)


# ── Unidades, estatus y fronteras ─────────────────────────────────────────────


def test_una_unidad_que_atraviesa_regimenes_es_una_sola_y_no_se_trocea(mini: Lote) -> None:
    china = [u for u in mini.unidades if u.clave == "710"]
    assert len(china) == 1
    assert china[0].kind == "dataset_unit"
    filas = [x for x in mini.lindes if x.unidad == "710"]
    assert len(filas) == sum(
        g["properties"]["gwcode"] == 710
        for g in topo_mini()["objects"]["cshapes_2_gw"]["geometries"])
    assert "atravesar" in china[0].nota


def test_los_alias_entre_parentesis_son_nombres(mini: Lote) -> None:
    rusia = next(u for u in mini.unidades if u.clave == "365")
    assert [(n.texto, n.primario) for n in rusia.nombres] == [
        ("Russia (Soviet Union)", True), ("Russia", False), ("Soviet Union", False)]


@pytest.mark.parametrize(("nombre", "esperados"), [
    ("Macedonia (FYROM/North Macedonia)",
     ["Macedonia (FYROM/North Macedonia)", "Macedonia", "FYROM", "North Macedonia"]),
    ("New Guinea (German New Guinea) (Kaiser Wilhelmsland)",
     ["New Guinea (German New Guinea) (Kaiser Wilhelmsland)", "New Guinea", "German New Guinea",
      "Kaiser Wilhelmsland"]),
    # Un paréntesis con coma es una parte, no un alias.
    ("Kashmir (North, Azad)", ["Kashmir (North, Azad)", "Kashmir"]),
    ("Spain", ["Spain"]),
    # La barra y la coma, también fuera de los paréntesis.
    ("Italy/Sardinia", ["Italy/Sardinia", "Italy", "Sardinia"]),
    ("Vietnam, Democratic Republic of",
     ["Vietnam, Democratic Republic of", "Vietnam", "Democratic Republic of Vietnam"]),
    ("Congo, Democratic Republic of (Zaire)",
     ["Congo, Democratic Republic of (Zaire)", "Congo, Democratic Republic of", "Congo",
      "Democratic Republic of Congo", "Zaire"]),
    # Ninguna regla: «Austria-Hungary» no es «Austria and Hungary».
    ("Bosnia-Herzegovina", ["Bosnia-Herzegovina", "Bosnia and Herzegovina"]),
    ("Austria-Hungary", ["Austria-Hungary"]),
])
def test_nombres(nombre: str, esperados: list[str]) -> None:
    assert [n.texto for n in cs._nombres(nombre)] == esperados


def test_un_codigo_propio_y_un_hueco_constan_en_la_unidad(mini: Lote) -> None:
    bosnia = next(u for u in mini.unidades if u.clave == "3461")
    assert "Código propio de CShapes" in bosnia.nota
    serbia = next(u for u in mini.unidades if u.clave == "340")
    assert "Sin fila en: 1918-12-01 a 2006-06-06" in serbia.nota
    # El hueco está en las lindes, no en la vigencia de la unidad.
    assert serbia.vigencia.puntos()[0] == "1886-01-01"


def test_el_estatus_es_una_relacion_con_el_owner_y_la_vigencia_de_la_fila(mini: Lote) -> None:
    r = next(x for x in mini.relaciones if x.src_ref == "cshapes:51:1886-01-01:colony")
    assert (r.sujeto, r.objeto, r.tipo) == ("51", "200", "colony_of")
    assert r.vigencia.puntos() == ("1886-01-01", "1886-01-01", "1962-08-06", "1962-08-06")
    assert r.attrs == {"status": "colony", "owner_gwcode": 200}
    r = next(x for x in mini.relaciones if x.sujeto == "600")
    assert (r.objeto, r.tipo) == ("220", "protectorate_of")


def test_un_mandato_es_una_dependencia() -> None:
    lote = cs.normaliza(sintetico(
        (feature(9, (1950, 1, 2), (1950, 2, 2)),
         atributo(9, "1950-01-02", "1950-02-02", "mandate", 8)),
        (feature(8, (1950, 1, 2), (1950, 2, 2)), atributo(8, "1950-01-02", "1950-02-02")),
    ))
    assert [(r.sujeto, r.objeto, r.tipo) for r in lote.relaciones] == [("9", "8", "dependency_of")]
    assert lote.relaciones[0].attrs["status"] == "mandate"


def test_una_ocupacion_no_es_una_relacion(mini: Lote) -> None:
    ocup = {(o.ocupada, o.ocupante) for o in mini.extra["ocupaciones"]}
    assert ocup == {("340", "300"), ("851", "850"), ("3461", "300")}
    assert not [r for r in mini.relaciones if r.sujeto == "3461"]
    o = next(o for o in mini.extra["ocupaciones"] if o.ocupada == "340")
    # La fila anterior acaba el 1915-10-01: el inicio arrastra la duda de mes de ese corte.
    assert o.vigencia.puntos() == ("1915-10-02", "1915-10-31", "1918-12-01", "1918-12-01")


def test_un_owner_que_no_es_un_gwcode_no_se_inventa(mini: Lote) -> None:
    """Danzig (0) y West Irian (1): ni Sociedad de Naciones ni ONU, que la fuente no las nombra."""
    assert not [r for r in mini.relaciones if r.sujeto == "291"]
    assert mini.contadores["sin_relacion:owner_0_status_mandate"] == 1
    assert mini.contadores["sin_relacion:owner_1_status_protectorate"] == 1
    x = linde(mini, "291", "1919-06-28")
    assert "owner 0 (no es un gwcode)" in x.nota
    assert informe(mini, x.locator).detalle["owner"] == "0"
    assert not [r for r in mini.relaciones if r.src_ref == "cshapes:851:1962-08-15:protectorate"]
    # La frontera se carga igual.
    assert linde(mini, "851", "1962-08-15").geom


def test_un_status_na_no_es_una_relacion(mini: Lote) -> None:
    x = linde(mini, "600", "1904-01-02")
    assert "sin estatus (N/A)" in x.nota
    assert mini.contadores["sin_relacion:owner_600_status_N/A"] == 2
    assert not [r for r in mini.relaciones if "1904" in r.src_ref]


def test_un_status_nuevo_se_cuenta_y_no_se_adivina() -> None:
    lote = cs.normaliza(sintetico(
        (feature(9, (1950, 1, 2), (1950, 2, 2)),
         atributo(9, "1950-01-02", "1950-02-02", "leased", 8)),
        (feature(8, (1950, 1, 2), (1950, 2, 2)), atributo(8, "1950-01-02", "1950-02-02")),
    ))
    assert lote.relaciones == [] and lote.extra["ocupaciones"] == []
    assert lote.contadores["sin_relacion:status_leased"] == 1


def test_independiente_no_tiene_relacion(mini: Lote) -> None:
    assert not [r for r in mini.relaciones if r.sujeto == "2"]


def test_fronteras_parcialmente_indefinidas(mini: Lote) -> None:
    x = linde(mini, "710", "1886-01-01")
    assert (x.boundary_kind, x.certainty) == ("frontier_zone", "schematic")
    assert "parcialmente indefinidas" in x.nota
    y = linde(mini, "710", "1899-01-01")
    assert (y.boundary_kind, y.certainty) == ("linear", "approximate")
    assert informe(mini, x.locator).detalle["b_def"] == 0


def test_la_capital_va_en_la_nota_y_en_el_detalle(mini: Lote) -> None:
    x = linde(mini, "710", "1899-01-01")
    assert "Capital: Beijing (" in x.nota
    cap = informe(mini, x.locator).detalle["capital"]
    # Con los valores: lo que comprueba que longitud y latitud no están cambiadas.
    assert cap == {"nombre": "Beijing", "lon": 116.388, "lat": 39.9289}


def test_una_fila_sin_capital_se_carga() -> None:
    lote = uno_solo(capname=None, caplong=None, caplat=None)
    assert "Capital" not in lote.lindes[0].nota
    assert lote.informe[0].detalle["capital"] is None
    assert lote.contadores["capitales"] == 0


def test_cada_fila_da_una_linde_y_una_fila_de_informe(mini: Lote) -> None:
    assert len(mini.lindes) == len(geojson_mini()["features"])
    assert {i.estado for i in mini.informe} == {"cargada"}
    assert {x.locator for x in mini.lindes} == {i.locator for i in mini.informe}


def test_la_misma_geometria_que_la_fila_anterior_se_cuenta_y_se_queda(mini: Lote) -> None:
    """Jamaica en 1962: la frontera no cambia, el estatus sí."""
    a, b = linde(mini, "51", "1886-01-01"), linde(mini, "51", "1962-08-06")
    assert a.geom == b.geom
    assert mini.contadores["filas_con_la_geometria_de_la_anterior"] >= 1


def test_el_mismo_contenido_da_lo_mismo() -> None:
    a, b = cs.normaliza(captura()), cs.normaliza(captura())
    assert [(x.src_ref, x.geom, x.nota) for x in a.lindes] == [
        (x.src_ref, x.geom, x.nota) for x in b.lindes]


def test_el_nombre_no_decide_lo_que_ya_se_sabe_que_falla(mini: Lote) -> None:
    dudas = {p.unidad: p for p in mini.propuestas}
    assert dudas["710"].candidatos == ["wikidata:Q865"]
    assert dudas["678"].candidatos == ["wikidata:Q878"]
    assert dudas["710"].tipo == "casamiento_dudoso"
    hf._valida_lote(cs.FUENTE, mini)


def test_una_duda_conocida_no_nombra_una_unidad_que_no_esta() -> None:
    assert uno_solo().propuestas == []


# ── Los cruces de ChronoAtlas (puro) ──────────────────────────────────────────


def cruce(origen: str = "cshapes-710", destino: str = "wikidata:Q865", tipo: str = "same-state",
          por_que: str = "porque sí", desde: str = "", hasta: str = "", revisado: bool = True,
          licencia: str = "CC-BY-NC-SA-4.0") -> tuple:
    return (origen, destino, tipo, por_que, desde, hasta, revisado, licencia)


def test_un_cruce_es_una_evidencia_con_su_vigencia_y_su_licencia() -> None:
    c: Counter = Counter()
    [e] = cs.evidencias_de_cruces([cruce(hasta="1949-12-08")], c)
    assert (e.unidad, e.destino, e.metodo, e.relacion) == ("710", "wikidata:Q865",
                                                           "cruce_chronoatlas", "misma")
    assert e.licencia == "CC-BY-NC-SA-4.0"
    assert e.vigencia is not None and e.vigencia.puntos() == (None, None, "1949-12-08",
                                                              "1949-12-08")
    assert e.confidence == "probable"
    assert "porque sí" in e.texto and "same-state" in e.texto
    assert c["cruces_como_evidencia"] == 1


def test_un_cruce_sin_limites_vale_mientras_existan_los_dos() -> None:
    [e] = cs.evidencias_de_cruces([cruce(por_que="")], Counter())
    assert e.vigencia is None
    assert e.texto == "ChronoAtlas (same-state)"


def test_una_dependencia_no_se_escribe_al_reves() -> None:
    """`cshapes-200` → British Raj: `dependencia_de` diría que el Reino Unido depende del Raj."""
    [e] = cs.evidencias_de_cruces([cruce("cshapes-200", tipo="dependency", desde="1919-05-01")],
                                  Counter())
    assert e.relacion == "contiene"
    assert "dependency" in e.texto
    # `contiene` no es geométrico aquí, y quien lea la evidencia tiene que saberlo.
    assert "no es inclusión geométrica" in e.texto
    assert e.vigencia is not None and e.vigencia.start_earliest == "1919-05-01"


def test_un_cruce_sin_revisar_vale_menos() -> None:
    [e] = cs.evidencias_de_cruces([cruce(revisado=False)], Counter())
    assert e.confidence == "possible"


def test_lo_que_no_sirve_de_los_cruces_se_cuenta() -> None:
    c: Counter = Counter()
    assert cs.evidencias_de_cruces([
        cruce(destino="cliopatria-kingdom-of-x"),
        cruce(destino="alguna-polity"),
        cruce(origen="otra-cosa"),
        cruce(tipo="vecina"),
        cruce(desde="hacia 1900"),
    ], c) == []
    assert c["cruces_a_otro_dataset"] == 1
    assert c["cruces_sin_referencia"] == 1
    assert c["cruces_con_origen_ilegible"] == 1
    assert c["cruces_de_tipo_desconocido:vecina"] == 1
    assert c["cruces_con_fecha_ilegible"] == 1
    assert c["cruces_leidos"] == 5


def _t(ini: int | None, fin: int | None) -> hf._Tramo:
    return hf._Tramo(ini, fin, None if ini is None else f"i{ini}",
                     None if fin is None else f"f{fin}")


@pytest.mark.parametrize(("cubiertos", "esperado"), [
    ([], [(0, 100)]),
    ([(0, 100)], []),
    ([(None, None)], []),
    ([(-5, 200)], []),
    ([(200, 300)], [(0, 100)]),
    ([(10, 20)], [(0, 10), (20, 100)]),
    ([(0, 20)], [(20, 100)]),
    ([(80, None)], [(0, 80)]),
    ([(10, 20), (20, 30), (50, 60)], [(0, 10), (30, 50), (60, 100)]),
])
def test_lo_que_los_cruces_no_cubren(cubiertos: list, esperado: list) -> None:
    restos = cs.resta_tramos(_t(0, 100), [_t(*c) for c in cubiertos])
    assert [(r.ini, r.fin) for r in restos] == esperado


def test_lo_que_queda_de_un_tramo_conserva_el_texto_de_sus_extremos() -> None:
    a, b = cs.resta_tramos(_t(0, 100), [_t(10, 20)])
    assert (a.ini_txt, a.fin_txt) == ("i0", "i10")
    assert (b.ini_txt, b.fin_txt) == ("f20", "f100")
    [c] = cs.resta_tramos(_t(0, None), [_t(None, 20)])
    assert (c.ini, c.fin, c.ini_txt, c.fin_txt) == (20, None, "f20", None)


@pytest.mark.parametrize(("texto", "pg"), [("1949", "1949-01-01"), ("1949-12", "1949-12-01"),
                                           ("1949-12-08", "1949-12-08")])
def test_fechas_de_un_cruce(texto: str, pg: str) -> None:
    assert cs._fecha_edtf(texto) == pg


# ── Contra Postgres ───────────────────────────────────────────────────────────


class _Conexion:
    """`commit`/`rollback` como savepoints de una transacción exterior. Ver el módulo."""

    def __init__(self, real: psycopg.Connection) -> None:
        self.real = real
        with real.cursor() as cur:
            cur.execute("SAVEPOINT carga")

    def cursor(self, *a: Any, **k: Any) -> psycopg.Cursor:
        return self.real.cursor(*a, **k)

    def commit(self) -> None:
        with self.real.cursor() as cur:
            cur.execute("RELEASE SAVEPOINT carga")
            cur.execute("SAVEPOINT carga")

    def rollback(self) -> None:
        with self.real.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT carga")

    def transaction(self, *a: Any, **k: Any) -> Any:
        return self.real.transaction(*a, **k)


#: Lo que un derivado o la web por defecto leería, y lo que la carga no debe tocar.
DERIVADOS = ("geo.entidad", "geo.entidad_codigo", "geo.entidad_frontera", "hist.shape_tierra",
             "hist.reparto_solape", "hist.reparto_area", "hist.linde_editorial",
             "hist.v_polity", "hist.v_shape", "hist.v_tie", "hist.v_relation", "hist.v_name",
             "hist.v_entity_code")
RASTRO = ("hist.polity", "hist.territory", "hist.territory_shape", "hist.tie", "hist.entity_name",
          "hist.entity_code", "hist.relation", "hist.assertion", "hist.source",
          "hist.fuente_informe", "hist.equivalencia", "staging.hist_identidad_propuesta",
          "staging.hist_cruce", "public.entities")


def recuentos(c: Any, tablas: tuple[str, ...]) -> dict[str, int]:
    out = {}
    with c.cursor() as cur:
        for t in tablas:
            cur.execute(f"SELECT count(*) FROM {t}")
            out[t] = cur.fetchone()[0]
    return out


@pytest.fixture(scope="module")
def _sin_rastro() -> Iterator[None]:
    """Con otra conexión: el módulo entero no deja nada."""
    with psycopg.connect(DSN) as c:
        antes = recuentos(c, RASTRO)
        c.rollback()
    yield
    with psycopg.connect(DSN) as c:
        assert recuentos(c, RASTRO) == antes


@pytest.fixture()
def conn(_sin_rastro: None) -> Iterator[_Conexion]:
    with psycopg.connect(DSN) as real:
        with real.cursor() as cur:
            cur.execute("""SELECT count(*) FROM hist.interpretation_assertion ia
                             JOIN hist.interpretation i ON i.id = ia.interpretation_id
                            WHERE i.key = 'cshapes_2_0'""")
            if cur.fetchone()[0]:
                pytest.fail("la interpretación cshapes_2_0 no está vacía en esta BD")
        try:
            yield _Conexion(real)
        finally:
            real.rollback()


def filas(c: Any, sql: str, *params: Any) -> list[tuple]:
    with c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def carga_mini(c: Any, lote: Lote | None = None, **kw: Any) -> Counter:
    return hf.carga(c, cs.FUENTE, lote or cs.normaliza(captura()), extra=cs.carga_extra, **kw)


def destino_defecto(c: Any, qid: str, nombre: str, ini: str, fin: str | None,
                    geom: dict[str, Any] | None = None) -> str:
    """Una polity de la interpretación por defecto, con su territorio y, si se da, su linde."""
    with c.cursor() as cur:
        cur.execute("""INSERT INTO hist.assertion (locator, note) VALUES (%s, 'prueba')
                       RETURNING id""", (f"prueba cshapes {qid}",))
        asrt = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
        pid = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.polity (entity_id, start_earliest, start_latest,
                            end_earliest, end_latest, assertion_id)
                       VALUES (%s, %s::date, %s::date, %s::date, %s::date, %s)""",
                    (pid, ini, ini, fin, fin, asrt))
        cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, is_primary,
                            assertion_id)
                       VALUES (%s, %s, 'en', true, %s)""", (pid, nombre, asrt))
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                            assertion_id)
                       VALUES (%s, 'wikidata', %s, true, %s)""", (pid, qid, asrt))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('territory') RETURNING id")
        ter = cur.fetchone()[0]
        cur.execute("INSERT INTO hist.territory (entity_id, territory_kind) VALUES (%s, 'country')",
                    (ter,))
        cur.execute("""INSERT INTO hist.tie (subject_id, territory_id, tie_type, start_earliest,
                            start_latest, end_earliest, end_latest, assertion_id)
                       VALUES (%s, %s, 'sovereign_of', %s::date, %s::date, %s::date, %s::date,
                               %s)""",
                    (pid, ter, ini, ini, fin, fin, asrt))
        if geom is not None:
            ewkb, motivo = hf.normaliza_geometria(geom)
            assert ewkb is not None, motivo
            cur.execute("""INSERT INTO hist.territory_shape (territory_id, geom_core,
                                start_earliest, start_latest, end_earliest, end_latest, src_ref,
                                assertion_id)
                           VALUES (%s, ST_GeomFromEWKB(%s), %s::date, %s::date, %s::date, %s::date,
                                   %s, %s)""",
                        (ter, ewkb, ini, ini, fin, fin, f"ohm_relation:{qid[1:]}", asrt))
    return str(pid)


def inserta_cruce(c: Any, *cruces: tuple) -> None:
    with c.cursor() as cur:
        for o, d, t, p, a, b, r, li in cruces:
            cur.execute(
                """INSERT INTO staging.hist_cruce (raw_source_id, version, fichero, dataset,
                        ref_origen, ref_destino, tipo, por_que, desde, hasta, revisado, licencia)
                   VALUES ('chronoatlas', 'p', 'polity-crosswalk.yaml', 'cshapes_2_0', %s, %s, %s,
                           %s, %s, %s, %s, %s)""", (o, d, t, p, a, b, r, li))


def equivalencias(c: Any) -> list[tuple]:
    return sorted(filas(c, """SELECT code.code, q.relacion, q.metodo, q.licencia_evidencia,
                                     q.start_earliest::text, q.end_latest::text, q.confidence
                                FROM hist.equivalencia q
                                JOIN hist.interpretation i ON i.id = q.interpretation_id
                                JOIN hist.v_entity_code_interp code ON code.entity_id = q.polity_id
                                 AND code.scheme = 'cshapes_gw'
                               WHERE i.key = 'cshapes_2_0'"""), key=str)


@con_bd
def test_carga_y_segundo_run_sin_cambios(conn: _Conexion) -> None:
    lote = cs.normaliza(captura())
    c = carga_mini(conn, lote)
    assert c["lindes_nuevas"] == len(lote.lindes)
    assert c["unidades_nuevas"] == len(lote.unidades)
    assert c["relaciones_escritas"] == len(lote.relaciones) + 3
    assert c["ocupaciones_escritas"] == 3
    assert hf.cambios(c)
    # Otra normalización entera, como un comando nuevo.
    assert hf.cambios(carga_mini(conn)) == {}


@con_bd
def test_un_simulacro_no_deja_nada(conn: _Conexion) -> None:
    antes = recuentos(conn, RASTRO)
    c = carga_mini(conn, dry_run=True)
    assert c["lindes_nuevas"] > 0
    assert recuentos(conn, RASTRO) == antes


@con_bd
def test_lo_cargado_se_lee_como_se_afirma(conn: _Conexion) -> None:
    carga_mini(conn)
    # La fila, con final exclusivo y la duda del inicio en `certain`.
    [(prec, ini, tarde, fin, ini_cierto, kind, cert)] = filas(
        conn, """SELECT "precision", start_earliest::text, start_latest::text, end_latest::text,
                        lower(certain)::text, boundary_kind, certainty
                   FROM hist.v_shape_interp
                  WHERE interpretacion = 'cshapes_2_0' AND src_ref = 'cshapes:710:1899-01-01'""")
    assert (prec, ini, tarde, fin, ini_cierto) == ("day", "1899-01-01", "1899-12-31", "1913-01-01",
                                                   "1899-12-31")
    assert (kind, cert) == ("linear", "approximate")
    # Lo que se pinta: una linde por territorio, y el último día sigue dentro.
    sql = """SELECT codigo, boundary_kind, polity_kind FROM hist.shape_de('cshapes_2_0', %s::date)
              WHERE codigo = 'cshapes_gw:51'"""
    assert filas(conn, sql, "1962-08-05") == [("cshapes_gw:51", "linear", "dataset_unit")]
    assert filas(conn, sql, "2019-12-31") == [("cshapes_gw:51", "linear", "dataset_unit")]
    assert filas(conn, sql, "2020-01-01") == []
    assert filas(conn, sql, "1885-12-31") == []
    # La unidad sigue abierta aunque su linde no.
    [(fin_pronto, fin_tarde)] = filas(
        conn, """SELECT p.end_earliest::text, p.end_latest::text FROM hist.polity p
                  JOIN hist.v_entity_code_interp c ON c.entity_id = p.entity_id
                 WHERE c.interpretacion = 'cshapes_2_0' AND c.code = '51'""")
    assert (fin_pronto, fin_tarde) == ("2020-01-01", None)
    # El informe, entero y con los atributos del paquete.
    assert filas(conn, """SELECT estado, count(*) FROM hist.fuente_informe
                           WHERE raw_source_id = 'cshapes_2_0' GROUP BY 1""") == [
        ("cargada", len(geojson_mini()["features"]))]
    [(detalle,)] = filas(conn, """SELECT detalle FROM hist.fuente_informe
                                   WHERE raw_source_id = 'cshapes_2_0'
                                     AND locator = 'gwcode 51, del 1886-01-01 al 1962-08-05'""")
    assert (detalle["status"], detalle["owner"], detalle["owner_nombre"]) == (
        "colony", "200", "United Kingdom")


@con_bd
def test_las_relaciones_y_las_ocupaciones_se_escriben_con_su_vigencia(conn: _Conexion) -> None:
    carga_mini(conn)
    assert filas(conn, """SELECT r.relation_type, r.start_earliest::text, r.end_latest::text,
                                 r.attrs
                            FROM hist.relation r
                            JOIN hist.interpretation_assertion ia USING (assertion_id)
                            JOIN hist.interpretation i ON i.id = ia.interpretation_id
                           WHERE i.key = 'cshapes_2_0'
                             AND r.src_ref = 'cshapes:51:1886-01-01:colony'""") == [
        ("colony_of", "1886-01-01", "1962-08-06", {"status": "colony", "owner_gwcode": 200})]
    filas_ocup = filas(conn, """SELECT o.code, d.code, t.start_earliest::text, t.end_latest::text
                                  FROM hist.v_tie_interp t
                                  JOIN hist.v_tie_interp s ON s.territory_id = t.territory_id
                                   AND s.tie_type = 'sovereign_of'
                                   AND s.interpretacion = 'cshapes_2_0'
                                  JOIN hist.v_entity_code_interp o ON o.entity_id = t.subject_id
                                   AND o.scheme = 'cshapes_gw'
                                  JOIN hist.v_entity_code_interp d ON d.entity_id = s.subject_id
                                   AND d.scheme = 'cshapes_gw'
                                 WHERE t.interpretacion = 'cshapes_2_0'
                                   AND t.tie_type = 'occupies' ORDER BY d.code::int""")
    assert filas_ocup == [("300", "340", "1915-10-02", "1918-12-01"),
                          ("850", "851", "1963-05-01", "1969-09-17"),
                          ("300", "3461", "1886-01-01", "1908-10-07")]
    # Lo que se pinta sigue siendo la unidad ocupada, no el ocupante.
    assert filas(conn, """SELECT codigo FROM hist.shape_de('cshapes_2_0', '1916-01-01')
                           WHERE codigo = 'cshapes_gw:340'""") == [("cshapes_gw:340",)]


@con_bd
def test_una_ocupacion_que_cambia_o_se_va_cuenta_como_cambio(conn: _Conexion) -> None:
    carga_mini(conn)
    gj, topo = geojson_mini(), topo_mini()
    for g in topo["objects"]["cshapes_2_gw"]["geometries"]:
        if g["properties"]["gwcode"] == 340 and g["properties"]["status"] == "occupied":
            g["properties"]["status"] = "independent"
    c = carga_mini(conn, cs.normaliza(captura(gj, topo)))
    assert c["ocupaciones_borradas"] == 1
    assert hf.cambios(c)["relaciones_borradas"] == 1
    assert hf.cambios(carga_mini(conn, cs.normaliza(captura(gj, topo)))) == {}


@con_bd
def test_una_ocupacion_que_cambia_de_final_se_actualiza(conn: _Conexion) -> None:
    """Mismo ocupante, territorio e inicio: es la misma fila de `hist.tie`, con otro final."""
    carga_mini(conn)
    gj, topo = geojson_mini(), topo_mini()
    f = next(x["properties"] for x in gj["features"]
             if x["properties"]["gwcode"] == 340 and x["properties"]["gwsyear"] == 1915)
    f.update(gweyear=1917, gwemonth=3, gweday=4, gwedate="03.03.1917 23:00:00")
    g = next(x["properties"] for x in topo["objects"]["cshapes_2_gw"]["geometries"]
             if x["properties"]["gwcode"] == 340 and x["properties"]["start"].startswith("1915"))
    g["end"] = "1917-03-04"
    c = carga_mini(conn, cs.normaliza(captura(gj, topo)))
    assert c["ocupaciones_escritas"] == 1 and c["ocupaciones_borradas"] == 0
    assert c["relaciones_escritas"] > 0
    assert filas(conn, """SELECT t.start_earliest::text, t.end_latest::text
                            FROM hist.v_tie_interp t
                            JOIN hist.v_tie_interp s ON s.territory_id = t.territory_id
                             AND s.tie_type = 'sovereign_of' AND s.interpretacion = 'cshapes_2_0'
                            JOIN hist.v_entity_code_interp d ON d.entity_id = s.subject_id
                             AND d.scheme = 'cshapes_gw' AND d.code = '340'
                           WHERE t.interpretacion = 'cshapes_2_0' AND t.tie_type = 'occupies'
                       """) == [("1915-10-02", "1917-03-05")]
    assert hf.cambios(carga_mini(conn, cs.normaliza(captura(gj, topo)))) == {}


@con_bd
def test_una_unidad_ocupada_que_desaparece_se_va_con_su_vinculo(conn: _Conexion) -> None:
    """El vínculo `occupies` tiene como sujeto a otra unidad: `_borra_unidad` no lo busca."""
    carga_mini(conn)
    gj, topo = geojson_mini(), topo_mini()
    gj["features"] = [f for f in gj["features"] if f["properties"]["gwcode"] != 3461]
    geoms = topo["objects"]["cshapes_2_gw"]["geometries"]
    topo["objects"]["cshapes_2_gw"]["geometries"] = [
        g for g in geoms if g["properties"]["gwcode"] != 3461]
    c = carga_mini(conn, cs.normaliza(captura(gj, topo)))
    assert c["unidades_borradas"] == 1
    assert filas(conn, """SELECT count(*) FROM hist.v_tie_interp
                           WHERE interpretacion = 'cshapes_2_0' AND tie_type = 'occupies'""") == [
        (2,)]
    assert hf.cambios(carga_mini(conn, cs.normaliza(captura(gj, topo)))) == {}


@con_bd
def test_el_freno_salta_si_desaparece_la_capa_y_permitir_borrado_lo_quita(conn: _Conexion) -> None:
    carga_mini(conn)
    gj = geojson_mini()
    solo = next(f for f in gj["features"] if f["properties"]["gwcode"] == 2)
    topo = topo_mini()
    pk = next(g for g in topo["objects"]["cshapes_2_gw"]["geometries"]
              if g["properties"]["gwcode"] == 2)
    gj["features"], topo["objects"]["cshapes_2_gw"]["geometries"] = [solo], [pk]
    lote = cs.normaliza(captura(gj, topo))
    # Es una unidad de 13: en una capa pequeña el freno solo mira que no quede nada...
    vacio = Lote(version="2.0")
    vacio.extra["ocupaciones"] = []
    with pytest.raises(hf.FrenoDeSeguridad):
        carga_mini(conn, vacio)
    c = carga_mini(conn, lote, permitir_borrado=True)
    assert c["unidades_borradas"] == len(cs.normaliza(captura()).unidades) - 1
    assert filas(conn, """SELECT count(*) FROM hist.v_shape_interp
                           WHERE interpretacion = 'cshapes_2_0'""") == [(1,)]


@con_bd
def test_ejecuta_guarda_los_dos_ficheros_en_el_raw_lake(
        conn: _Conexion, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bruto = json.dumps(geojson_mini()).encode()
    pkg = paquete(None)
    csv = tmp_path / "v.csv"
    csv.write_text(
        "source_id,version,ref,url,fichero,sha256,bytes,revisado,nota\n"
        f"cshapes_2_0,2.0,,https://x/g.geojson,{cs.FICHERO_GEOJSON},{hf.sha256(bruto)},,2026,n\n"
        f"cshapes_2_0,2.0,,https://x/p.tar.gz,{cs.FICHERO_PAQUETE},{hf.sha256(pkg)},,2026,n\n",
        encoding="utf-8")
    monkeypatch.setattr(hf, "_CSV_VERSIONES", csv)
    geo, ext = tmp_path / "g.geojson", tmp_path / "p.tar.gz"
    geo.write_bytes(bruto)
    ext.write_bytes(pkg)
    cache = tmp_path / "cache"
    c = hf.ejecuta("cshapes_2_0", conn, None, archivo=geo, extra=[ext],  # type: ignore[arg-type]
                   cache_dir=cache)
    assert c["lindes_nuevas"] > 0
    assert (cache / "raw" / "cshapes_2_0" / f"{hf.sha256(pkg)}.tar.gz").read_bytes() == pkg
    assert (cache / "raw" / "cshapes_2_0" / f"{hf.sha256(bruto)}.geojson").read_bytes() == bruto
    assert [(u, v) for u, v in filas(
        conn, """SELECT document_url, content_type FROM raw.raw_documents
                  WHERE source_id = 'cshapes_2_0' AND document_url LIKE 'https://x/%%'
                  ORDER BY 1""")] == [("https://x/g.geojson", "application/geo+json"),
                                      ("https://x/p.tar.gz", "application/gzip")]
    [(version, ref)] = filas(conn, """SELECT version, version_ref FROM hist.interpretacion_fuente f
                                        JOIN hist.interpretation i ON i.id = f.interpretation_id
                                       WHERE i.key = 'cshapes_2_0'""")
    assert version == "2.0" and ref["paquete_r_sha256"] == hf.sha256(pkg)
    assert hf.cambios(hf.ejecuta("cshapes_2_0", conn, None, archivo=geo,  # type: ignore[arg-type]
                                 extra=[ext], cache_dir=cache)) == {}


@con_bd
def test_aislada_nada_alimenta_los_derivados(conn: _Conexion) -> None:
    antes = recuentos(conn, DERIVADOS)
    carga_mini(conn)
    assert recuentos(conn, DERIVADOS) == antes
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM geo.sincronizar_hist_polity()")
    assert recuentos(conn, DERIVADOS) == antes
    # Y la licencia que lee la web.
    assert filas(conn, """SELECT licencia_spdx, no_comercial, share_alike, aislada
                            FROM hist.v_interpretacion_licencia
                           WHERE interpretacion = 'cshapes_2_0'""") == [
        ("CC-BY-NC-SA-4.0", True, True, True)]


@con_bd
def test_la_web_lee_la_cita_y_que_esta_modificado(conn: _Conexion) -> None:
    """De la vista, que es lo único que lee la web: en `hist.source.note` no la vería nadie."""
    carga_mini(conn)
    [(atribucion, aviso)] = filas(conn, """SELECT atribucion, aviso
                                             FROM hist.v_interpretacion_licencia
                                            WHERE interpretacion = 'cshapes_2_0'""")
    assert "Schvitz et al. 2022" in atribucion
    assert "Mapping The International System, 1886-2017" in aviso
    assert "10.1177/00220027211013563" in aviso
    assert "Modificado: geometría reparada" in aviso
    assert "no comercial" in aviso


@con_bd
def test_un_cruce_casa_cada_tramo_con_su_regimen(conn: _Conexion) -> None:
    """El 710, sin trocear ninguna fila: cada equivalencia lleva su vigencia y su licencia."""
    chinas = next(f for f in geojson_mini()["features"]
                  if f["properties"]["gwcode"] == 710)["geometry"]
    qing = destino_defecto(conn, "Q90000001", "Qing", "1636-01-01", "1912-01-01", chinas)
    roc = destino_defecto(conn, "Q90000002", "China", "1912-01-01", None, chinas)
    rpc = destino_defecto(conn, "Q90000003", "People's Republic", "1949-10-01", None, chinas)
    inserta_cruce(
        conn,
        cruce(destino="wikidata:Q90000001", por_que=""),
        cruce(destino="wikidata:Q90000002", hasta="1949-12-08"),
        cruce(destino="wikidata:Q90000003", desde="1949-12-08"),
        cruce(destino="cliopatria-republic-of-china"),
        cruce("cshapes-200", "wikidata:Q90000001", "dependency", revisado=False),
    )
    c = carga_mini(conn)
    assert c["cruces_leidos"] == 5 and c["cruces_como_evidencia"] == 4
    assert c["cruces_a_otro_dataset"] == 1
    nc = "CC-BY-NC-SA-4.0"
    assert equivalencias(conn) == sorted([
        ("200", "contiene", "cruce_chronoatlas", nc, "1886-01-01", "1912-01-01", "possible"),
        ("710", "misma", "cruce_chronoatlas", nc, "1886-01-01", "1912-01-01", "probable"),
        ("710", "misma", "cruce_chronoatlas", nc, "1912-01-01", "1949-12-08", "probable"),
        ("710", "misma", "cruce_chronoatlas", nc, "1949-12-08", None, "probable"),
    ], key=str)
    # El destino que coincide es el del tramo, y `shape_de` no se lo da a otro tiempo.
    por_destino = {d: (a, b) for d, a, b in filas(
        conn, """SELECT q.destino_id::text, q.start_earliest::text, q.end_latest::text
                   FROM hist.equivalencia q JOIN hist.interpretation i ON i.id = q.interpretation_id
                  WHERE i.key = 'cshapes_2_0' AND q.relacion = 'misma'""")}
    assert por_destino[qing] == ("1886-01-01", "1912-01-01")
    assert por_destino[roc] == ("1912-01-01", "1949-12-08")
    assert por_destino[rpc] == ("1949-12-08", None)
    assert hf.cambios(carga_mini(conn)) == {}


@con_bd
def test_por_nombre_casa_una_polity_con_el_tramo_comun(conn: _Conexion) -> None:
    """Jamaica, colonia hasta 1962: casa con la de OHM solo desde que esta existe."""
    jamaica = next(f for f in geojson_mini()["features"]
                   if f["properties"]["gwcode"] == 51)["geometry"]
    destino_defecto(conn, "Q90000004", "Jamaica", "1900-01-01", None, jamaica)
    carga_mini(conn)
    assert ("51", "misma", "nombre_vigencia_iou", "CC-BY-NC-SA-4.0", "1900-01-01", None,
            "possible") in equivalencias(conn)
    assert hf.cambios(carga_mini(conn)) == {}


@con_bd
def test_por_nombre_lo_que_no_cubre_la_vigencia_queda_para_una_persona(conn: _Conexion) -> None:
    """Jamaica de 1962: IoU perfecto, pero solo cubre el 41 % de la vida de la unidad 51."""
    jamaica = next(f for f in geojson_mini()["features"]
                   if f["properties"]["gwcode"] == 51)["geometry"]
    destino_defecto(conn, "Q90000005", "Jamaica", "1971-08-06", None, jamaica)
    carga_mini(conn)
    assert not [e for e in equivalencias(conn) if e[0] == "51"]
    [(motivo, licencia, cands)] = filas(
        conn, """SELECT motivo, licencia_evidencia, candidatos FROM staging.hist_identidad_propuesta
                  WHERE raw_source_id = 'cshapes_2_0' AND unidad_ref = '51'""")
    assert "no cubre" in motivo and licencia == "CC-BY-NC-SA-4.0"
    assert cands[0]["ref"] == "wikidata:Q90000005"


@con_bd
def test_una_duda_conocida_impide_casar_por_nombre_y_un_cruce_lo_sigue_pudiendo(
        conn: _Conexion) -> None:
    china = next(f for f in geojson_mini()["features"]
                 if f["properties"]["gwcode"] == 710)["geometry"]
    roc = destino_defecto(conn, "Q865", "China", "1912-01-01", None, china)
    carga_mini(conn)
    assert not [e for e in equivalencias(conn) if e[0] == "710"]
    [(motivo, cands)] = filas(
        conn, """SELECT motivo, candidatos FROM staging.hist_identidad_propuesta
                  WHERE raw_source_id = 'cshapes_2_0' AND unidad_ref = '710'""")
    assert "República de China" in motivo and cands[0]["polity_id"] == roc
    inserta_cruce(conn, cruce(destino="wikidata:Q865", hasta="1949-12-08"))
    carga_mini(conn)
    assert [e[1:6] for e in equivalencias(conn) if e[0] == "710"] == [
        ("misma", "cruce_chronoatlas", "CC-BY-NC-SA-4.0", "1912-01-01", "1949-12-08")]


@con_bd
def test_sin_chronoatlas_carga_igual(conn: _Conexion) -> None:
    c = carga_mini(conn)
    assert c["cruces_leidos"] == 0
    assert c["lindes_nuevas"] > 0
    assert not [e for e in equivalencias(conn) if e[2] == "cruce_chronoatlas"]


def dudas_de(c: Any, unidad: str) -> list[tuple]:
    return filas(c, """SELECT motivo, candidatos, evidencia, licencia_evidencia
                         FROM staging.hist_identidad_propuesta
                        WHERE raw_source_id = 'cshapes_2_0' AND unidad_ref = %s
                          AND tipo = 'casamiento_dudoso'""", unidad)


def geom_mini(gwcode: int) -> dict[str, Any]:
    return next(f for f in geojson_mini()["features"]
                if f["properties"]["gwcode"] == gwcode)["geometry"]


@con_bd
def test_lo_que_un_cruce_no_cubre_sigue_buscandose_por_nombre(conn: _Conexion) -> None:
    """Rusia: los cruces llegan a 1991, y la Federación se quedaba sin equivalencia y sin duda."""
    jamaica = geom_mini(51)
    colonia = destino_defecto(conn, "Q90000006", "Colony of Jamaica", "1886-01-01", "1962-08-06",
                              jamaica)
    estado = destino_defecto(conn, "Q90000007", "Jamaica", "1962-08-06", None, jamaica)
    inserta_cruce(conn, cruce("cshapes-51", "wikidata:Q90000006"))
    c = carga_mini(conn)
    # El cruce se casa; el nombre, no, por mucho que el IoU sea 1.
    casadas = filas(conn, """SELECT q.destino_id::text, q.metodo FROM hist.equivalencia q
                               JOIN hist.interpretation i ON i.id = q.interpretation_id
                              WHERE i.key = 'cshapes_2_0'""")
    assert casadas == [(colonia, "cruce_chronoatlas")]
    [(motivo, cands, evidencia, licencia)] = dudas_de(conn, "51")
    assert "no cubren" in motivo and licencia == "CC-BY-NC-SA-4.0"
    assert [x["polity_id"] for x in cands] == [estado]
    assert cands[0]["ref"] == "wikidata:Q90000007"
    assert evidencia["origen"] == cs.ORIGEN_FUERA_DE_CRUCES
    assert evidencia["iou"][estado] == pytest.approx(1.0)
    # De 1962-08-06 al horizonte de `_Tramo.dias`; lo del cruce no cuenta.
    assert evidencia["dias_sin_cubrir"][estado] == (date(2030, 1, 1) - date(1962, 8, 6)).days
    assert c["dudas_fuera_de_los_cruces"] == 1
    assert hf.cambios(carga_mini(conn)) == {}
    assert len(dudas_de(conn, "51")) == 1


@con_bd
def test_un_mismo_lote_no_repite_las_dudas_de_los_cruces(conn: _Conexion) -> None:
    jamaica = geom_mini(51)
    destino_defecto(conn, "Q90000006", "Colony of Jamaica", "1886-01-01", "1962-08-06", jamaica)
    destino_defecto(conn, "Q90000007", "Jamaica", "1962-08-06", None, jamaica)
    inserta_cruce(conn, cruce("cshapes-51", "wikidata:Q90000006"))
    lote = cs.normaliza(captura())
    carga_mini(conn, lote)
    carga_mini(conn, lote)
    assert [p.unidad for p in lote.propuestas
            if p.evidencia.get("origen") == cs.ORIGEN_FUERA_DE_CRUCES] == ["51"]


@con_bd
def test_si_el_cruce_lo_cubre_todo_el_nombre_no_abre_duda(conn: _Conexion) -> None:
    jamaica = geom_mini(51)
    destino_defecto(conn, "Q90000006", "Colony of Jamaica", "1886-01-01", None, jamaica)
    destino_defecto(conn, "Q90000007", "Jamaica", "1962-08-06", None, jamaica)
    inserta_cruce(conn, cruce("cshapes-51", "wikidata:Q90000006"))
    c = carga_mini(conn)
    assert dudas_de(conn, "51") == []
    assert c["dudas_fuera_de_los_cruces"] == 0


@con_bd
def test_un_cruce_contiene_no_cubre_tiempo_y_el_nombre_va_a_duda(conn: _Conexion) -> None:
    """El Reino Unido solo tiene `dependency`: la tubería no lo busca por nombre, y aquí sí."""
    reino = destino_defecto(conn, "Q90000008", "United Kingdom", "1886-01-01", None, geom_mini(200))
    destino_defecto(conn, "Q90000009", "Raj", "1886-01-01", "1947-08-14", geom_mini(51))
    inserta_cruce(conn, cruce("cshapes-200", "wikidata:Q90000009", "dependency"))
    carga_mini(conn)
    [(_, cands, _, _)] = dudas_de(conn, "200")
    assert [x["polity_id"] for x in cands] == [reino]
    assert [e[1] for e in equivalencias(conn) if e[0] == "200"] == ["contiene"]


@con_bd
def test_un_cruce_que_no_se_acepta_no_estorba_al_nombre(conn: _Conexion) -> None:
    """Sin evidencia aceptada, la tubería casa por nombre: una duda de más se lo impediría."""
    destino_defecto(conn, "Q90000007", "Jamaica", "1900-01-01", None, geom_mini(51))
    destino_defecto(conn, "Q90000011", "Qing", "1636-01-01", None, geom_mini(710))
    inserta_cruce(
        conn,
        cruce("cshapes-51", "wikidata:Q90000010"),  # OHM no lo tiene
        cruce("cshapes-710", "wikidata:Q90000011"),  # este sí: otra unidad no cambia nada
    )
    carga_mini(conn)
    assert dudas_de(conn, "51") == []
    assert [e[2] for e in equivalencias(conn) if e[0] == "51"] == ["nombre_vigencia_iou"]


@con_bd
def test_con_un_iou_bajo_lo_de_fuera_del_cruce_no_abre_duda(conn: _Conexion) -> None:
    destino_defecto(conn, "Q90000006", "Colony of Jamaica", "1886-01-01", "1962-08-06",
                    geom_mini(51))
    destino_defecto(conn, "Q90000007", "Jamaica", "1962-08-06", None, geom_mini(710))
    inserta_cruce(conn, cruce("cshapes-51", "wikidata:Q90000006"))
    carga_mini(conn)
    assert dudas_de(conn, "51") == []


@con_bd
def test_lo_decidido_por_una_persona_cuenta_como_cubierto(
        conn: _Conexion, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    jamaica = geom_mini(51)
    destino_defecto(conn, "Q90000006", "Colony of Jamaica", "1886-01-01", "1962-08-06", jamaica)
    destino_defecto(conn, "Q90000007", "Jamaica", "1962-08-06", None, jamaica)
    inserta_cruce(conn, cruce("cshapes-51", "wikidata:Q90000006"))
    carga_mini(conn)
    assert dudas_de(conn, "51")
    csv = tmp_path / "revisada.csv"
    csv.write_text(",".join(hf.COLUMNAS_IDENTIDAD) + "\n" + ",".join({
        "fuente": "cshapes_2_0", "unidad": "51", "destino": "wikidata:Q90000007",
        "relacion": "misma", "desde": "1962-08-06", "nota": "revisado", "revisor": "prueba",
        "fecha": "2026-11-05",
    }.get(k, "") for k in hf.COLUMNAS_IDENTIDAD) + "\n", encoding="utf-8")
    monkeypatch.setattr(hf, "_CSV_IDENTIDAD", csv)
    carga_mini(conn)  # la decisión entra en esta carga: la siguiente ya la ve al calcular las dudas
    carga_mini(conn)
    assert dudas_de(conn, "51") == []


@con_bd
def test_lo_que_queda_fuera_de_lo_decidido_sigue_abriendo_duda(
        conn: _Conexion, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Una persona dice quién es hasta 1970: de ahí en adelante el nombre sigue siendo una duda."""
    jamaica = geom_mini(51)
    destino_defecto(conn, "Q90000006", "Colony of Jamaica", "1886-01-01", "1962-08-06", jamaica)
    estado = destino_defecto(conn, "Q90000007", "Jamaica", "1962-08-06", None, jamaica)
    destino_defecto(conn, "Q90000012", "Otra", "1962-08-06", "1970-01-01", jamaica)
    inserta_cruce(conn, cruce("cshapes-51", "wikidata:Q90000006"))
    csv = tmp_path / "revisada.csv"
    csv.write_text(",".join(hf.COLUMNAS_IDENTIDAD) + "\n" + ",".join({
        "fuente": "cshapes_2_0", "unidad": "51", "destino": "wikidata:Q90000012",
        "relacion": "misma", "desde": "1962-08-06", "hasta": "1970-01-01", "nota": "revisado",
        "revisor": "prueba", "fecha": "2026-11-05",
    }.get(k, "") for k in hf.COLUMNAS_IDENTIDAD) + "\n", encoding="utf-8")
    monkeypatch.setattr(hf, "_CSV_IDENTIDAD", csv)
    carga_mini(conn)
    carga_mini(conn)
    [(_, cands, evidencia, _)] = dudas_de(conn, "51")
    assert [x["polity_id"] for x in cands] == [estado]
    assert evidencia["dias_sin_cubrir"][estado] == (date(2030, 1, 1) - date(1970, 1, 1)).days
