"""El adaptador de Historical Basemaps, sin red ni BD: captura, fechas, unión, informe y relaciones.

El fixture y su licencia: `fixtures/historical_basemaps/README.md`. Lo que necesita Postgres (fechas
de verdad, `hist.shape_de`, casar identidad, segundo run) está en `test_historical_basemaps_db.py`.
"""
from __future__ import annotations

import csv
import gzip
import io
import tarfile
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import shapely
from shapely import wkb
from shapely.geometry import box

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import Captura, Lote, Pin, VersionNoFijada
from datamaps_ingest.sources import historical_basemaps as h

FIXTURE = Path(__file__).parent / "fixtures" / "historical_basemaps"
REF = hf.pin("historical_basemaps").ref
#: El tar de `{"a": b"uno\\n", "b": b"dos\\n"}`.
SHA256_TAR_MINIMO = "7bfad8ce9504aef810c3a5dd85f09b0cfbab2ff27a06da83aaeb13baf1ccb44a"
#: Features del fixture, en todos los ficheros.
TOTAL_FEATURES = 56


def _ficheros() -> dict[str, bytes]:
    """Lo que tendría la captura: las fotos del fixture y unos LICENSE e index.json de juguete."""
    out = {f"geojson/{p.name}": p.read_bytes() for p in sorted((FIXTURE / "geojson").iterdir())}
    out["LICENSE"] = b"GNU GENERAL PUBLIC LICENSE\n"
    out["index.json"] = b'{"years": []}\n'
    return out


def _captura() -> Captura:
    return h.captura_de(_ficheros(), REF, "https://example.org/arbol", None)


@pytest.fixture(scope="module")
def lote() -> Lote:
    return h.normaliza(_captura())


def _informe(lote: Lote) -> dict[str, hf.FilaInforme]:
    return {i.locator: i for i in lote.informe}


def _linde(lote: Lote, foto: str, clave: str) -> hf.Linde:
    return next(x for x in lote.lindes if x.src_ref == f"hbm:{foto}:{clave}")


def _unidad(lote: Lote, clave: str) -> hf.Unidad:
    return next(u for u in lote.unidades if u.clave == clave)


def _relaciones(lote: Lote) -> set[tuple[str, str, str, str]]:
    return {(r.sujeto, r.objeto, r.tipo, r.attrs["foto"]) for r in lote.relaciones}


# ── El fixture ────────────────────────────────────────────────────────────────


def test_el_fixture_lleva_su_licencia_y_su_atribucion() -> None:
    readme = (FIXTURE / "README.md").read_text(encoding="utf-8")
    assert "GPL-3.0" in readme and "Ourednik" in readme and h.FUENTE.atribucion in readme
    assert REF in readme


# ── Las fechas ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("fichero", "anio", "ini", "fin"), [
    ("world_100.geojson", 100, "0100-01-01", "0101-01-01"),
    ("world_2010.geojson", 2010, "2010-01-01", "2011-01-01"),
    # bcN es N a. C., que es el año astronómico −(N−1): restar sin más desfasaría un año.
    ("world_bc1.geojson", 0, "0001-01-01 BC", "0001-01-01"),
    ("world_bc2.geojson", -1, "0002-01-01 BC", "0001-01-01 BC"),
    ("world_bc323.geojson", -322, "0323-01-01 BC", "0322-01-01 BC"),
    ("world_bc4000.geojson", -3999, "4000-01-01 BC", "3999-01-01 BC"),
])
def test_cada_foto_vale_un_anio_y_el_final_es_exclusivo(fichero: str, anio: int, ini: str,
                                                        fin: str) -> None:
    f = h.foto_de(f"geojson/{fichero}")
    assert f is not None and f.anio == anio and f.cabe_en_date
    v = f.vigencia
    assert v.puntos() == (ini, ini, fin, fin) and v.precision == "year"
    # Ida y vuelta: del texto de Postgres se vuelve al mismo año, y el final es el año siguiente.
    assert hf.orden_fecha(ini) == (anio, 1, 1)
    assert hf.orden_fecha(fin) == (anio + 1, 1, 1)
    hf._valida_vigencia(v)


@pytest.mark.parametrize("n", [1, 2, 3, 100, 323, 2000, 4000, 4700])
def test_la_ida_y_vuelta_de_antes_de_cristo(n: int) -> None:
    f = h.foto_de(f"world_bc{n}.geojson")
    assert f is not None and f.anio == 1 - n
    assert f.vigencia.start_earliest == f"{n:04d}-01-01 BC"


@pytest.mark.parametrize("n", [5000, 8000, 10000, 123000])
def test_lo_que_no_cabe_en_date_no_tiene_fecha_que_acotar(n: int) -> None:
    f = h.foto_de(f"world_bc{n}.geojson")
    assert f is not None and not f.cabe_en_date


@pytest.mark.parametrize("ruta", ["geojson/places.geojson", "geojson/world_bc300.qmd",
                                  "geojson/world_.geojson", "index.json"])
def test_lo_que_no_es_una_foto(ruta: str) -> None:
    assert h.foto_de(ruta) is None


def test_la_vigencia_no_llega_hasta_la_foto_siguiente(lote: Lote) -> None:
    x = _linde(lote, "world_bc1", "beta")
    assert x.vigencia.puntos() == ("0001-01-01 BC", "0001-01-01 BC", "0001-01-01", "0001-01-01")
    assert _linde(lote, "world_100", "beta").vigencia.start_earliest == "0100-01-01"


def test_la_vigencia_de_la_unidad_es_el_casco_de_sus_fotos(lote: Lote) -> None:
    longa = _unidad(lote, "longa")  # solo aparece en bc1 y en 1900
    assert longa.vigencia.puntos() == ("0001-01-01 BC", "0001-01-01 BC", "1901-01-01", "1901-01-01")
    assert {x.src_ref for x in lote.lindes if x.unidad == "longa"} == {
        "hbm:world_bc1:longa", "hbm:world_1900:longa"}
    assert "casco" in longa.nota and "2 instantáneas" in longa.nota
    assert _unidad(lote, "futura").nota.startswith("Una sola instantánea (world_1900)")


# ── El informe: cada feature, una vez ─────────────────────────────────────────


def test_ninguna_feature_se_pierde_ni_se_cuenta_dos_veces(lote: Lote) -> None:
    cargadas = sum(len(i.detalle["features"]) for i in lote.informe if i.estado == "cargada")
    otras = sum(1 for i in lote.informe if i.estado != "cargada")
    assert cargadas + otras == TOTAL_FEATURES == lote.contadores["features_leidas"]


def test_las_filas_omitidas_y_rechazadas_por_motivo(lote: Lote) -> None:
    motivos = Counter((i.estado, i.motivo.split(":")[0]) for i in lote.informe
                      if i.estado != "cargada")
    assert motivos == {
        ("omitida", h.MOTIVO_FUERA_DE_RANGO): 2,
        ("omitida", "procedencia_sin_verificar"): 10,
        ("omitida", h.MOTIVO_SIN_NOMBRE): 2,
        ("omitida", h.MOTIVO_NOMBRE_SIN_LETRAS): 1,
        ("rechazada", hf.MOTIVO_GEOM_VACIA): 2,
        ("rechazada", hf.MOTIVO_GEOM_ROTA): 1,
    }
    assert lote.contadores["omitidas:world_bc5000"] == 2
    assert lote.contadores["omitidas:world_1492"] == 10


def test_lo_anterior_al_4713_ac_va_al_informe_sin_fechas(lote: Lote) -> None:
    i = _informe(lote)
    fila = i["world_bc5000.geojson#0"]
    assert (fila.estado, fila.motivo, fila.nombre) == ("omitida", h.MOTIVO_FUERA_DE_RANGO,
                                                       "Neanderthal")
    assert fila.start_earliest is None and fila.end_latest is None
    assert fila.detalle == {"fichero": "world_bc5000.geojson", "feature": 0}
    assert not any(u.clave == "neanderthal" for u in lote.unidades)


def test_world_1492_no_se_carga_y_va_al_informe(lote: Lote) -> None:
    fila = _informe(lote)["world_1492.geojson#0"]
    assert fila.estado == "omitida" and fila.motivo.startswith("procedencia_sin_verificar")
    assert "Native Land" in fila.motivo
    assert fila.nombre == "Očhéthi Šakówiŋ"
    assert (fila.start_earliest, fila.end_latest) == ("1492-01-01", "1493-01-01")
    assert not any("world_1492" in x.src_ref for x in lote.lindes)
    assert not any(u.clave.startswith("očhéthi") for u in lote.unidades)


def test_sin_nombre_y_nombre_que_no_es_un_nombre(lote: Lote) -> None:
    i = _informe(lote)
    assert i["world_bc1.geojson#1"].motivo == h.MOTIVO_SIN_NOMBRE  # NAME nulo
    assert i["world_bc1.geojson#2"].motivo == h.MOTIVO_SIN_NOMBRE  # solo espacios
    assert i["world_bc1.geojson#3"].motivo == h.MOTIVO_NOMBRE_SIN_LETRAS
    assert i["world_bc1.geojson#3"].nombre == "?"
    # Un '?' sería una sola unidad con todos los polígonos anónimos que lo lleven.
    assert not any(u.clave == "?" for u in lote.unidades)


# ── El indicio de procedencia de world_1492 ───────────────────────────────────


def _indicio(lote: Lote, foto: str, clave: str) -> dict[str, Any] | None:
    return _informe(lote)[f"{foto}.geojson: {clave}"].detalle.get(h.INDICIO_1492)


def test_una_linde_parecida_a_1492_se_carga_y_el_informe_lo_dice(lote: Lote) -> None:
    """Caja de 2x2 movida 0,2: 3,6 de intersección y 4,4 de unión."""
    assert _indicio(lote, "world_1600", "yankton") == {
        "nombre": "Yankton", "iou": 0.818, "mismo_nombre": True}
    assert _linde(lote, "world_1600", "yankton").nota == ""


def test_el_indicio_va_por_geometria_aunque_cambie_la_grafia(lote: Lote) -> None:
    assert _indicio(lote, "world_1600", "yup'ik & cup'ik") == {
        "nombre": "Yup’ik/Cup’ik", "iou": 0.818, "mismo_nombre": False}


def test_el_indicio_compara_con_el_rotulo_unido(lote: Lote) -> None:
    """En 1492 son dos features y en 1600 una: partes sueltas darían 0,5 y una marca engañosa."""
    assert _indicio(lote, "world_1600", "partida") == {
        "nombre": "Partida", "iou": 1.0, "mismo_nombre": True}


def test_el_atajo_por_areas_no_descarta_lo_que_supera_el_umbral(lote: Lote) -> None:
    """Dentro de la caja de 1492, con el 70 % de su área: el IoU es justo ese cociente."""
    assert _indicio(lote, "world_1600", "menor") == {
        "nombre": "Menor", "iou": 0.7, "mismo_nombre": True}


@pytest.mark.parametrize(("foto", "clave"), [
    ("world_1600", "lejana"),   # IoU 0,14: mismo nombre y solape, pero no se parece
    ("world_1600", "castile"),  # fuera de América: Estados que comparten forma entre fotos
    ("world_100", "beta"),      # sin nada parecido en la foto
])
def test_lo_que_no_es_indicio(lote: Lote, foto: str, clave: str) -> None:
    assert _indicio(lote, foto, clave) is None


@pytest.mark.parametrize(("foto", "clave", "nombre"), [
    ("world_1600", "beothuk", "Beothuk"),
    ("world_100", "beothuk", "Beothuk"),  # también antes de 1492: el parecido no tiene dirección
    ("world_1900", "yankton", "Yankton"),
])
def test_un_contorno_identico_es_indicio_y_el_iou_lo_separa(lote: Lote, foto: str, clave: str,
                                                            nombre: str) -> None:
    assert _indicio(lote, foto, clave) == {"nombre": nombre, "iou": 1.0, "mismo_nombre": True}


def test_los_contadores_del_indicio(lote: Lote) -> None:
    c = lote.contadores
    assert c["indicio_1492:lindes"] == 7
    assert c["indicio_1492:mismo_nombre"] == 6
    assert c["indicio_1492:contorno_identico"] == 4  # Beothuk ×2, Partida, el Yankton de 1900
    assert c["indicio_1492:unidades"] == 5


def test_sin_la_foto_sin_verificar_no_hay_indicio() -> None:
    ficheros = {k: v for k, v in _ficheros().items() if "world_1492" not in k}
    c = h.normaliza(h.captura_de(ficheros, REF, "u", None)).contadores
    assert not any(k.startswith("indicio_1492") for k in c)


# ── Las geometrías ────────────────────────────────────────────────────────────


def test_area_cero_se_rechaza_tenga_o_no_nombre(lote: Lote) -> None:
    i = _informe(lote)
    for loc, nombre in (("world_bc1.geojson#4", None), ("world_100.geojson#8", "Sliver")):
        assert (i[loc].estado, i[loc].motivo, i[loc].nombre) == (
            "rechazada", hf.MOTIVO_GEOM_VACIA, nombre)
    assert not any(u.clave == "sliver" for u in lote.unidades)


def test_un_anillo_que_no_se_puede_construir_rechaza_su_fila(lote: Lote) -> None:
    fila = _informe(lote)["world_100.geojson#7"]
    assert fila.estado == "rechazada" and fila.motivo.startswith(hf.MOTIVO_GEOM_ROTA)
    assert fila.nombre == "Rota"
    assert not any(u.clave == "rota" for u in lote.unidades)


def test_una_invalida_se_repara_y_se_une_a_las_demas_partes(lote: Lote) -> None:
    x = _linde(lote, "world_bc1", "alfa")
    fila = _informe(lote)[x.locator]
    assert fila.detalle["features"] == [0, 5] and fila.detalle["reparadas"] == 1
    # La pajarita, el anillo de dos puntos y las dos de área cero: inválida no es rechazada.
    assert lote.contadores["geometrias_invalidas"] == 4
    g = wkb.loads(x.geom)
    assert g.is_valid and g.geom_type == "MultiPolygon"
    # Caja de 4 en -40 y pajarita de dos triángulos de 1 en -28.
    assert g.area == pytest.approx(6.0)


def test_una_unidad_repartida_en_varias_features_es_una_sola_linde(lote: Lote) -> None:
    grecia = [x for x in lote.lindes if x.src_ref == "hbm:world_1930:greece"]
    assert len(grecia) == 1
    assert wkb.loads(grecia[0].geom).area == pytest.approx(8.0)
    assert _informe(lote)[grecia[0].locator].detalle["features"] == [0, 1]
    # alfa en bc1, greece y chinese warlords en 1930, fiji en 1900.
    assert lote.contadores["lindes_de_varias_features"] == 4
    assert lote.contadores["features_unidas"] == 8


def test_el_antimeridiano_no_se_rompe_al_unir_fiji(lote: Lote) -> None:
    """Fiji real, con una parte a cada lado de ±180. Si la unión las cosiera, el mapa pintaría una
    banda alrededor del mundo: las partes siguen siendo dos y la superficie, la suma."""
    x = _linde(lote, "world_1900", "fiji")
    assert _informe(lote)[x.locator].detalle["features"] == [0, 1]
    g = wkb.loads(x.geom)
    oeste, este = [p for p in g.geoms if p.bounds[2] < 0], [p for p in g.geoms if p.bounds[0] > 0]
    assert len(oeste) == 1 and len(este) == 1 and len(g.geoms) == 2
    assert g.bounds[0] < -170 and g.bounds[2] > 170
    # La envolvente da la vuelta entera, pero la superficie no: es lo que la unión no debe tocar.
    assert g.area < 1.0
    assert not g.intersects(box(-170, -90, 170, 90))


def test_une_geometrias_no_cruza_el_antimeridiano() -> None:
    """Rusia: una parte a cada lado, que comparten el meridiano ±180 sin tocarse en el plano."""
    a, _ = hf.normaliza_geometria({"type": "MultiPolygon", "coordinates": [
        [[[170, 60], [180, 60], [180, 70], [170, 70], [170, 60]]]]})
    b, _ = hf.normaliza_geometria({"type": "MultiPolygon", "coordinates": [
        [[[-180, 60], [-170, 60], [-170, 70], [-180, 70], [-180, 60]]]]})
    assert a is not None and b is not None
    u = hf.une_geometrias([a, b])
    assert u is not None
    g = wkb.loads(u)
    assert len(g.geoms) == 2 and g.area == pytest.approx(200.0)
    assert shapely.get_srid(g) == 4326
    assert g.bounds == (-180.0, 60.0, 180.0, 70.0)


# ── BORDERPRECISION ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(("foto", "clave", "esperado"), [
    ("world_100", "beta", ("exact", "linear", "probable")),                # 3
    ("world_100", "alfa", ("approximate", "linear", "probable")),          # 2
    ("world_100", "epsilon", ("schematic", "frontier_zone", "possible")),  # 1
    ("world_100", "gamma", ("unknown", "linear", "possible")),             # 0
    ("world_100", "delta", ("unknown", "linear", "possible")),             # nulo
    ("world_bc1", "alfa", ("schematic", "frontier_zone", "possible")),     # 1 y 3: la más floja
])
def test_borderprecision(lote: Lote, foto: str, clave: str, esperado: tuple[str, str, str]) -> None:
    x = _linde(lote, foto, clave)
    assert (x.certainty, x.boundary_kind, x.confidence) == esperado
    assert x.evidence_kind == "reconstructed"


def test_el_valor_sin_definir_consta_en_la_nota(lote: Lote) -> None:
    assert "BORDERPRECISION sin valor válido: 0" in _linde(lote, "world_100", "gamma").nota
    assert "BORDERPRECISION sin valor válido: None" in _linde(lote, "world_100", "delta").nota
    assert _informe(lote)["world_100.geojson: gamma"].detalle["BORDERPRECISION"] == [0]
    assert "BORDERPRECISION" not in _linde(lote, "world_100", "beta").nota


@pytest.mark.parametrize(("foto", "clave", "esperado"), [
    ("world_100", "epsilon", {"TYPE": ["kingdom"],
                              "wikipedia": ["https://en.wikipedia.org/wiki/Epsilon"]}),
    ("world_100", "zeta", {"type": ["culture"], "weblnks": ["https://example.org/zeta"]}),
    ("world_100", "eta", {"INFO_UR": ["https://doi.org/10.0/eta"], "CONTROL": ["Beta"]}),
    ("world_100", "beta", {}),
])
def test_el_informe_conserva_el_tipo_y_los_enlaces_de_la_fuente(lote: Lote, foto: str, clave: str,
                                                                esperado: dict[str, Any]) -> None:
    detalle = _informe(lote)[f"{foto}.geojson: {clave}"].detalle
    assert {k: v for k, v in detalle.items() if k in h._CAMPOS_DEL_DETALLE} == esperado
    # polity_kind no los usa: solo unas pocas fotos los traen, y con un vocabulario propio.
    assert _unidad(lote, clave).kind == "dataset_unit"


@pytest.mark.parametrize(("brutos", "esperado"), [
    ([1], h.PRECISIONES[1]), ([2, 3], h.PRECISIONES[2]), ([3, None], h.PRECISIONES[3]),
    ([0, None], h.PRECISION_DESCONOCIDA), ([], h.PRECISION_DESCONOCIDA),
    (["3"], h.PRECISIONES[3]), (["x"], h.PRECISION_DESCONOCIDA), ([7], h.PRECISION_DESCONOCIDA),
])
def test_precision_de(brutos: list[Any], esperado: h.Precision) -> None:
    assert h.precision_de(brutos) == esperado


# ── SUBJECTO y PARTOF ─────────────────────────────────────────────────────────


def test_las_relaciones_son_las_que_nombran_otra_unidad(lote: Lote) -> None:
    assert _relaciones(lote) == {
        ("epsilon", "beta", "dependency_of", "world_100"),
        ("epsilon", "alfa", "member_of", "world_100"),
        ("delta", "beta", "member_of", "world_100"),
        ("eta", "longa", "dependency_of", "world_100"),
        ("zeta", "futura", "dependency_of", "world_100"),
    }
    for r in lote.relaciones:
        assert r.vigencia.puntos() == ("0100-01-01", "0100-01-01", "0101-01-01", "0101-01-01")
        assert r.src_ref.startswith("hbm:")


def test_una_unidad_no_depende_de_si_misma(lote: Lote) -> None:
    assert not any(r.sujeto == r.objeto for r in lote.relaciones)
    assert _linde(lote, "world_bc1", "beta").nota == ""


def test_los_valores_basura_no_son_relaciones_ni_notas(lote: Lote) -> None:
    assert lote.contadores["subjecto_basura"] == 1  # '3'
    assert lote.contadores["partof_basura"] == 1    # 'true'
    nota = _linde(lote, "world_100", "gamma").nota
    assert "SUBJECTO" not in nota and "PARTOF" not in nota
    assert h._valor_util("3") == "" and h._valor_util("true") == "" and h._valor_util(" ") == ""
    assert h._valor_util("(Russian and Japanese claim)") == "(Russian and Japanese claim)"


def test_lo_que_no_nombra_una_unidad_va_a_la_nota(lote: Lote) -> None:
    assert "SUBJECTO: Spanish Habsburg" in _linde(lote, "world_100", "delta").nota
    assert "PARTOF: Baltic archeological cultures" in _linde(lote, "world_bc1", "alfa").nota
    assert lote.contadores["subjecto_sin_unidad"] == 1
    assert lote.contadores["partof_sin_unidad"] == 1


def test_fuera_de_la_vigencia_del_objeto_es_relacion_y_lo_dice(lote: Lote) -> None:
    """`futura` solo se rotula en 1900, pero la fuente nombra esa unidad: la relación consta,
    marcada para que quien lea decida, y no se queda en un texto que no se puede consultar."""
    r = next(x for x in lote.relaciones if x.objeto == "futura")
    assert r.attrs == {"campo": "SUBJECTO", "valor": "Futura", "foto": "world_100",
                       "objeto_fuera_de_vigencia": True}
    assert "SUBJECTO" not in _linde(lote, "world_100", "zeta").nota
    assert lote.contadores["subjecto_fuera_de_vigencia"] == 1
    assert lote.contadores["subjecto_a_relacion"] == 3


def test_dentro_del_casco_vale_aunque_esa_foto_no_tenga_su_linde(lote: Lote) -> None:
    r = next(x for x in lote.relaciones if x.sujeto == "eta")
    assert r.attrs == {"campo": "SUBJECTO", "valor": "Longa", "foto": "world_100",
                       "objeto_sin_linde_en_la_foto": True}
    assert lote.contadores["subjecto_sin_linde_en_la_foto"] == 1
    otra = next(x for x in lote.relaciones if x.sujeto == "epsilon" and x.objeto == "beta")
    assert "objeto_sin_linde_en_la_foto" not in otra.attrs


# ── La identidad ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("bruto", "clave"), [
    ("Chinese Warlords", "chinese warlords"),
    ("Chinese warlords", "chinese warlords"),
    ("Pomeranian culture ", "pomeranian culture"),
    ("Zacateco\xa0", "zacateco"),
    ("Kashtik   x", "kashtik x"),
    ("Strasse", "strasse"),
    ("Straße", "strasse"),
])
def test_la_clave_pliega_mayusculas_y_espacios(bruto: str, clave: str) -> None:
    assert h.clave_de(bruto) == clave


@pytest.mark.parametrize(("a", "b"), [
    ("Han", "Hän"), ("Awá", "Ãwa"), ("Wari", "Wari’"), ("Sami", "Sámi"),
    ("Kwakwaka'wakw", "Kwakwaka’wakw"), ("Algeria", "Algeria (FR)"),
])
def test_la_clave_no_funde_lo_que_distinguen_acentos_y_puntuacion(a: str, b: str) -> None:
    assert h.clave_de(a) != h.clave_de(b)


def test_dos_grafias_son_una_unidad_y_consta(lote: Lote) -> None:
    u = _unidad(lote, "chinese warlords")
    # Empatan a un uso: gana la primera por orden, y así siempre la misma.
    assert [(n.texto, n.primario) for n in u.nombres] == [("Chinese Warlords", True),
                                                          ("Chinese warlords", False)]
    assert lote.contadores["claves_con_varias_grafias"] == 2  # con ALFA/Alfa y Beta
    assert _linde(lote, "world_1930", "chinese warlords").unidad == "chinese warlords"
    assert _informe(lote)["world_1930.geojson: chinese warlords"].detalle["features"] == [2, 3]


def test_el_rotulo_mas_usado_es_el_primario(lote: Lote) -> None:
    assert [(n.texto, n.primario) for n in _unidad(lote, "alfa").nombres] == [
        ("Alfa", True), ("ALFA", False)]
    # 'Beta\xa0 ' es solo espacios de más: se limpia y es el mismo rótulo que 'Beta'.
    assert [n.texto for n in _unidad(lote, "beta").nombres] == ["Beta"]
    # Sin idioma: la fuente no lo declara.
    assert all(n.lang is None for u in lote.unidades for n in u.nombres)


def test_lo_casi_igual_no_se_funde_y_queda_avisado(lote: Lote) -> None:
    han, han2 = _unidad(lote, "han"), _unidad(lote, "hän")
    assert "Sin fundir con hän" in han.nota and "Sin fundir con han" in han2.nota
    # han, hän, las dos Indochinas y los tres Maoríes.
    assert lote.contadores["claves_casi_iguales"] == 7


def test_el_guion_tambien_se_avisa(lote: Lote) -> None:
    """`ohm.normaliza_nombre` lo cambia por un espacio: daba dos claves sin ningún aviso."""
    assert "Sin fundir con french indo-china" in _unidad(lote, "french indochina").nota
    assert "Sin fundir con french indochina" in _unidad(lote, "french indo-china").nota


def test_la_marca_de_codificacion_rota_vale_por_un_caracter(lote: Lote) -> None:
    assert "Sin fundir con maori, māori:" in _unidad(lote, "m?ori").nota
    assert "Sin fundir con m?ori, māori:" in _unidad(lote, "maori").nota
    assert "Sin fundir con m?ori, maori:" in _unidad(lote, "māori").nota
    assert "Sin fundir" not in _unidad(lote, "mari").nota


@pytest.mark.parametrize(("claves", "esperado"), [
    (["a?c", "abc"], {"a?c": ["a?c", "abc"], "abc": ["a?c", "abc"]}),
    (["a?c", "abbc"], {"a?c": ["a?c"], "abbc": ["abbc"]}),  # vale por uno, no por varios
    (["arag\ufffdn", "aragón"], {"arag\ufffdn": ["aragón", "arag\ufffdn"],
                                 "aragón": ["aragón", "arag\ufffdn"]}),
    (["algeria", "algeria (fr)"], {"algeria": ["algeria"], "algeria (fr)": ["algeria (fr)"]}),
    (["1.2", "12"], {"1.2": ["1.2", "12"], "12": ["1.2", "12"]}),
])
def test_parecidas_de(claves: list[str], esperado: dict[str, list[str]]) -> None:
    assert h.parecidas_de(claves) == esperado


def test_las_parecidas_son_solo_un_aviso(lote: Lote) -> None:
    claves = {u.clave for u in lote.unidades}
    assert {"maori", "māori", "m?ori", "french indochina", "french indo-china"} <= claves


def test_sin_qid_no_hay_evidencia_de_identidad(lote: Lote) -> None:
    """Se casa solo por nombre, vigencia e IoU, y eso lo decide la tubería común."""
    assert lote.identidad == [] and lote.propuestas == []
    assert h.FUENTE.casa_por_nombre is True
    assert all(c.scheme not in hf.ESQUEMAS_PROHIBIDOS for u in lote.unidades for c in u.codigos)
    assert all(u.codigos == [] and u.kind == "dataset_unit" for u in lote.unidades)


def test_la_ficha_es_la_de_la_160() -> None:
    f = h.FUENTE
    assert (f.source_id, f.interpretacion, f.esquema, f.prefijo_src, f.licencia_spdx) == (
        "historical_basemaps", "historical_basemaps", "hbm_name", "hbm:", "GPL-3.0-only")
    assert f.atribucion == "Historical Basemaps, A. Ourednik et al., GPL-3.0"


def test_el_lote_pasa_la_validacion_de_la_tuberia(lote: Lote) -> None:
    hf._valida_lote(h.FUENTE, lote)
    assert lote.version == "4b5039e"
    assert lote.version_ref["commit"] == REF


def test_el_primario_a_igual_uso_es_el_de_la_foto_mas_reciente() -> None:
    nombres = h._nombres_de([(100, "Alfa"), (1900, "Zeta"), (1900, "Zeta"), (100, "Alfa")])
    assert [(n.texto, n.primario) for n in nombres] == [("Zeta", True), ("Alfa", False)]


def test_es_determinista(lote: Lote) -> None:
    """El mismo contenido da el mismo lote: de eso vive el segundo run sin cambios."""
    otro = h.normaliza(_captura())
    assert [(x.src_ref, x.locator, x.geom, x.nota) for x in otro.lindes] == [
        (x.src_ref, x.locator, x.geom, x.nota) for x in lote.lindes]
    assert otro.unidades == lote.unidades and otro.relaciones == lote.relaciones
    assert otro.informe == lote.informe


# ── La captura ────────────────────────────────────────────────────────────────


@pytest.fixture()
def catalogo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    """El catálogo de sha256 apuntando a los ficheros del fixture."""
    ficheros = _ficheros()
    csv_ = tmp_path / "hbm.csv"
    with csv_.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["ref", "fichero", "sha256", "bytes"])
        for ruta, datos in ficheros.items():
            w.writerow([REF, ruta, hf.sha256(datos), len(datos)])
    monkeypatch.setattr(h, "_CSV_SHA256", csv_)
    return ficheros


def _tarball(ficheros: dict[str, bytes], *, mtime: int = 123, prefijo: str | None = None) -> bytes:
    """Como el de GitHub: gzip, carpeta con el commit y lo que no se usa alrededor."""
    prefijo = f"historical-basemaps-{REF}/" if prefijo is None else prefijo
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        carpeta = tarfile.TarInfo(prefijo + "geojson")
        carpeta.type = tarfile.DIRTYPE
        tar.addfile(carpeta)
        ruido = {"geojson/places.geojson": b"{}", "geojson/world_bc300.qmd": b"x",
                 "scripts/generateIndex.js": b"x"}
        for ruta, datos in {**ruido, **ficheros}.items():
            info = tarfile.TarInfo(prefijo + ruta)
            info.size, info.mtime = len(datos), mtime
            tar.addfile(info, io.BytesIO(datos))
    return gzip.compress(buf.getvalue(), mtime=mtime)


def test_archivo_con_el_tarball_de_github(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    f = tmp_path / "t.tar.gz"
    f.write_bytes(_tarball(catalogo))
    cap = h.capturar(None, f)
    assert cap.sha256 == hf.sha256(cap.contenido)
    assert cap.content_type == "application/x-tar" and cap.extension == "tar"
    assert cap.http_status is None
    assert cap.url == hf.pin("historical_basemaps").url
    # Lo que no está fijado (places, el .qmd, el código del repo) no viaja al raw lake.
    assert h.lee_fijados(cap.contenido, h.fijados()) == catalogo
    with tarfile.open(fileobj=io.BytesIO(cap.contenido)) as tar:
        assert sorted(tar.getnames()) == sorted(catalogo)


def test_el_tar_de_la_captura_va_sin_comprimir_y_con_metadatos_fijos(catalogo: dict[str, bytes],
                                                                     tmp_path: Path) -> None:
    f = tmp_path / "t.tar.gz"
    f.write_bytes(_tarball(catalogo, mtime=123))
    cap = h.capturar(None, f)
    # `r:` rechaza cualquier compresión: la salida de zlib cambia entre versiones.
    with tarfile.open(fileobj=io.BytesIO(cap.contenido), mode="r:") as tar:
        miembros = tar.getmembers()
    assert miembros and {(m.mtime, m.uid, m.gid, m.uname, m.gname, m.mode) for m in miembros} == {
        (0, 0, 0, "", "", 0o644)}
    assert [m.name for m in miembros] == sorted(catalogo)


def test_los_mismos_ficheros_dan_siempre_los_mismos_bytes() -> None:
    """Fijado a mano: un cambio de formato daría otro documento en el raw lake."""
    tar = h.empaqueta({"b": b"dos\n", "a": b"uno\n"})
    assert hf.sha256(tar) == SHA256_TAR_MINIMO
    assert tar == h.empaqueta({"a": b"uno\n", "b": b"dos\n"})


def test_un_fichero_repetido_no_se_ingiere(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    """Un tar puede traer dos veces la misma ruta, y al extraer ganaría la segunda."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for ruta, datos in [*catalogo.items(), ("LICENSE", catalogo["LICENSE"])]:
            info = tarfile.TarInfo(ruta)
            info.size = len(datos)
            tar.addfile(info, io.BytesIO(datos))
    f = tmp_path / "t.tar"
    f.write_bytes(buf.getvalue())
    with pytest.raises(VersionNoFijada, match="LICENSE viene dos veces"):
        h.capturar(None, f)


def test_solo_son_fotos_las_de_la_carpeta_geojson() -> None:
    """Lo que no está en `geojson/` no es de la fuente, aunque se llame como una foto."""
    ficheros = {"otra/world_100.geojson": b"no es json",
                "geojson/world_1930.geojson": _ficheros()["geojson/world_1930.geojson"]}
    lote = h.normaliza(h.captura_de(ficheros, REF, "u", None))
    assert lote.contadores["fotos_leidas"] == 1
    assert {x.src_ref.split(":")[1] for x in lote.lindes} == {"world_1930"}


def test_dos_tarballs_distintos_dan_la_misma_captura(catalogo: dict[str, bytes],
                                                     tmp_path: Path) -> None:
    """Es a lo que se debe el tar propio: GitHub no sirve dos veces los mismos bytes."""
    a, b = tmp_path / "a.tgz", tmp_path / "b.tgz"
    a.write_bytes(_tarball(catalogo, mtime=1))
    b.write_bytes(_tarball(dict(reversed(catalogo.items())), mtime=2, prefijo="./"))
    assert a.read_bytes() != b.read_bytes()
    assert h.capturar(None, a).sha256 == h.capturar(None, b).sha256


def test_lo_que_deja_guardar_vale_como_archivo(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    f = tmp_path / "t.tar.gz"
    f.write_bytes(_tarball(catalogo))
    cap = h.capturar(None, f)
    guardado = tmp_path / "guardado.tar"
    guardado.write_bytes(cap.contenido)
    assert h.capturar(None, guardado).contenido == cap.contenido


def test_descarga_del_commit_fijado(catalogo: dict[str, bytes]) -> None:
    pedidas: list[str] = []

    class Respuesta:
        status = 200
        content = _tarball(catalogo)
        headers: dict[str, str] = {}

    class Sesion:
        def get(self, url: str) -> Respuesta:
            pedidas.append(url)
            return Respuesta()

    cap = h.capturar(Sesion(), None)
    assert pedidas == [f"https://codeload.github.com/aourednik/historical-basemaps/tar.gz/{REF}"]
    assert cap.http_status == 200
    assert cap.extra["index.json"].url.endswith(f"/{REF}/index.json")
    assert cap.extra["index.json"].http_status == 200


def test_la_captura_trae_los_anexos_que_exige_ejecuta(catalogo: dict[str, bytes], tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "t.tgz"
    f.write_bytes(_tarball(catalogo))
    cap = h.capturar(None, f)
    assert set(cap.extra) == {"index.json", "LICENSE"}
    assert cap.extra["LICENSE"].contenido == catalogo["LICENSE"]
    assert cap.extra["LICENSE"].extension == "txt"
    fila = Pin("historical_basemaps", "4b5039e", REF, "u", "index.json",
               hf.sha256(catalogo["index.json"]), None, "", "")
    monkeypatch.setattr(hf, "pines", lambda _=None: [fila])
    hf._exige_captura_fijada("historical_basemaps", cap)
    sin_anexos = Captura(cap.contenido, cap.url, cap.content_type, cap.extension, cap.sha256)
    with pytest.raises(VersionNoFijada, match="index.json"):
        hf._exige_captura_fijada("historical_basemaps", sin_anexos)


def test_un_fichero_cambiado_no_se_ingiere(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    cambiado = dict(catalogo)
    datos = bytearray(cambiado["geojson/world_100.geojson"])
    datos[10] = ord("Z")  # mismo tamaño
    cambiado["geojson/world_100.geojson"] = bytes(datos)
    f = tmp_path / "t.tgz"
    f.write_bytes(_tarball(cambiado))
    with pytest.raises(VersionNoFijada, match="world_100.*sha256"):
        h.capturar(None, f)


def test_otro_tamano_no_se_llega_a_leer(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    f = tmp_path / "t.tgz"
    f.write_bytes(_tarball({**catalogo, "LICENSE": b"otra licencia, mas larga que la fijada\n"}))
    with pytest.raises(VersionNoFijada, match="LICENSE mide"):
        h.capturar(None, f)


def test_si_falta_un_fichero_no_se_ingiere(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    f = tmp_path / "t.tgz"
    f.write_bytes(_tarball({k: v for k, v in catalogo.items() if k != "LICENSE"}))
    with pytest.raises(VersionNoFijada, match="faltan 1.*LICENSE"):
        h.capturar(None, f)


def test_una_foto_que_no_esta_fijada_no_se_ingiere(catalogo: dict[str, bytes],
                                                   tmp_path: Path) -> None:
    f = tmp_path / "t.tgz"
    f.write_bytes(_tarball({**catalogo, "geojson/world_1234.geojson": b"{}"}))
    with pytest.raises(VersionNoFijada, match="world_1234"):
        h.capturar(None, f)


def test_lo_que_no_es_un_tar_no_se_ingiere(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    f = tmp_path / "t.tgz"
    f.write_bytes(b"esto no es un tar")
    with pytest.raises(VersionNoFijada, match="no se puede leer como tar"):
        h.capturar(None, f)


def test_no_usa_archivo_extra(catalogo: dict[str, bytes], tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="archivo-extra"):
        h.capturar(None, tmp_path / "x", [tmp_path / "y"])


def test_un_catalogo_de_otro_commit_no_vale(tmp_path: Path) -> None:
    f = tmp_path / "c.csv"
    f.write_text("ref,fichero,sha256,bytes\notro,LICENSE,abc,1\n", encoding="utf-8")
    with pytest.raises(VersionNoFijada, match="actualiza los dos"):
        h.fijados(f)


def test_el_catalogo_real_cubre_la_version_fijada() -> None:
    fijo = h.fijados()
    fotos = [r for r in fijo if h.foto_de(r) is not None]
    assert len(fotos) == 54
    # También lo que no se carga: lo cuenta el informe, y sin ello no se podría reconstruir.
    for r in ("world_1492", "world_bc5000", "world_bc8000", "world_bc10000", "world_bc123000"):
        assert f"geojson/{r}.geojson" in fijo
    assert {"LICENSE", "README.md", "CONTRIBUTING.md", "index.json"} <= set(fijo)
    assert "geojson/places.geojson" not in fijo
    # El sha256 de index.json es el de la fila de hist_fuentes_versiones.csv, y esa fila nombra el
    # fichero como es en el repositorio: está en la raíz, no en geojson/.
    assert fijo["index.json"].sha256 == hf.pin("historical_basemaps", "index.json").sha256
    # El LICENSE es el GPL-3.0 que se revisó.
    assert fijo["LICENSE"].sha256 == (
        "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903")


def test_un_json_roto_aborta_sin_cargar_nada_a_medias() -> None:
    malos = {"geojson/world_100.geojson": b"{no es json"}
    cap = h.captura_de(malos, REF, "u", None)
    with pytest.raises(ValueError):
        h.normaliza(cap)
    sin_features = h.captura_de({"geojson/world_100.geojson": b"{}"}, REF, "u", None)
    with pytest.raises(ValueError, match="world_100.geojson no trae `features`"):
        h.normaliza(sin_features)
