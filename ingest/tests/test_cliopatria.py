"""El adaptador de Cliopatria: sin BD ni red, con una mini-instantánea real en `fixtures/`."""
from __future__ import annotations

import io
import json
import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import Captura, EvidenciaIdentidad, Lote, Vigencia
from datamaps_ingest.sources import cliopatria as m

FIXTURES = Path(__file__).parent / "fixtures" / "cliopatria"
MINI = FIXTURES / "cliopatria_mini.geojson"
CAJA = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}


def features() -> list[dict[str, Any]]:
    return json.loads(MINI.read_text(encoding="utf-8"))["features"]


def fila(nombre: str | None, desde: Any = 100, hasta: Any = 120, **kw: Any) -> dict[str, Any]:
    """Una fila construida a mano, para lo que la fuente no tiene."""
    geometria = kw.pop("geometry", CAJA)
    props = {"Name": nombre, "FromYear": desde, "ToYear": hasta, "Area": 1.0, "Type": "POLITY",
             "Wikipedia": "", "Wikidata": "", "SeshatID": "", "Components": "", "MemberOf": ""}
    props.update(kw)
    return {"type": "Feature", "properties": props, "geometry": geometria}


@pytest.fixture(scope="module")
def lote() -> Lote:
    return m.normaliza_features(features())


def linde(lote: Lote, locator: str) -> hf.Linde:
    return next(x for x in lote.lindes if x.locator == locator)


def unidad(lote: Lote, clave: str) -> hf.Unidad:
    return next(u for u in lote.unidades if u.clave == clave)


def informe(lote: Lote, locator: str) -> hf.FilaInforme:
    return next(i for i in lote.informe if i.locator == locator)


def propuesta(lote: Lote, nombre: str) -> hf.Propuesta:
    return next(p for p in lote.propuestas if p.unidad == nombre)


def evidencias(lote: Lote, nombre: str) -> list[EvidenciaIdentidad]:
    return [e for e in lote.identidad if e.unidad == nombre]


def tramo(desde: str, hasta: str) -> tuple[str, str, str, str]:
    return (desde, desde, hasta, hasta)


# ── El fixture y la ficha ─────────────────────────────────────────────────────


def test_el_fixture_lleva_licencia_y_atribucion() -> None:
    texto = (FIXTURES / "README.md").read_text(encoding="utf-8")
    assert "CC BY 4.0" in texto
    assert "Seshat Global History Databank" in texto
    assert "10.1038/s41597-025-04516-9" in texto
    assert "simplif" in texto  # CC BY pide decir qué se ha cambiado


def test_la_atribucion_es_la_de_la_semilla_de_la_160() -> None:
    migracion = Path(__file__).resolve().parents[2] / "db" / "migrations"
    semilla = (migracion / "160_fronteras_historicas_fuentes.up.sql").read_text(encoding="utf-8")
    assert f"'{m.FUENTE.atribucion}'" in semilla


def test_la_atribucion_del_lote_lleva_la_version_fijada(lote: Lote) -> None:
    p = hf.pin("cliopatria")
    assert lote.version == p.version
    assert lote.atribucion == m.ATRIBUCION.format(version=p.version)
    assert lote.version_ref["commit"] == p.ref


def test_la_atribucion_lleva_la_version_de_verdad_y_no_la_de_la_semilla(
        monkeypatch: pytest.MonkeyPatch) -> None:
    # Hoy las dos coinciden: con una versión inventada se ve de cuál sale.
    fijada = replace(hf.pin("cliopatria"), version="v9.9.9")
    monkeypatch.setattr(hf, "pin", lambda *a, **k: fijada)
    lote = m.normaliza_features([fila("A")])
    assert lote.version == "v9.9.9"
    assert "v9.9.9" in lote.atribucion
    assert "v0.2.1" not in lote.atribucion


def test_como_se_clasifica_lo_que_se_carga(lote: Lote) -> None:
    # La web los lee: lo que dice Cliopatria es una reconstrucción aproximada.
    x = linde(lote, "Gabon|2024|2024")
    assert (x.certainty, x.boundary_kind, x.confidence, x.evidence_kind) == (
        "approximate", "linear", "probable", "reconstructed")
    assert unidad(lote, "Gabon").kind == "dataset_unit"
    assert unidad(lote, "(British Empire)").kind == "dataset_unit"


def test_el_esquema_y_el_prefijo_no_son_reservados(lote: Lote) -> None:
    hf._valida_lote(m.FUENTE, lote)  # lo que `carga` comprueba antes de escribir
    assert m.FUENTE.esquema == "cliopatria"
    assert all(x.src_ref.startswith("cliopatria:") for x in lote.lindes)


def test_normalizar_dos_veces_da_los_mismos_bytes() -> None:
    a, b = m.normaliza_features(features()), m.normaliza_features(features())
    assert [(x.src_ref, x.geom) for x in a.lindes] == [(x.src_ref, x.geom) for x in b.lindes]
    assert [u.nota for u in a.unidades] == [u.nota for u in b.unidades]


# ── La captura ────────────────────────────────────────────────────────────────


def _zip(**ficheros: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nombre, texto in ficheros.items():
            z.writestr(nombre.replace("__", "."), texto)
    return buf.getvalue()


def _fijada(monkeypatch: pytest.MonkeyPatch, contenido: bytes) -> None:
    p = hf.pin("cliopatria")
    fijada = hf.Pin(p.source_id, p.version, p.ref, p.url, p.fichero, hf.sha256(contenido),
                    len(contenido), p.revisado, p.nota)
    monkeypatch.setattr(hf, "pin", lambda *a, **k: fijada)


def test_un_archivo_que_no_es_el_fijado_no_se_ingiere(tmp_path: Path) -> None:
    f = tmp_path / "otro.zip"
    f.write_bytes(_zip(a__geojson="{}"))
    with pytest.raises(hf.VersionNoFijada):
        m.capturar(None, f)


def test_capturar_de_un_archivo_y_de_la_red(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    contenido = _zip(a__geojson=MINI.read_text(encoding="utf-8"))
    _fijada(monkeypatch, contenido)
    f = tmp_path / "c.zip"
    f.write_bytes(contenido)
    de_disco = m.capturar(None, f)
    assert de_disco.sha256 == hf.sha256(contenido)
    assert de_disco.http_status is None

    class Respuesta:
        status, content = 200, contenido

    class Sesion:
        def __init__(self) -> None:
            self.urls: list[str] = []

        def get(self, url: str) -> Respuesta:
            self.urls.append(url)
            return Respuesta()

    s = Sesion()
    de_red = m.capturar(s, None)
    assert s.urls == [hf.pin("cliopatria").url]
    assert (de_red.contenido, de_red.http_status) == (contenido, 200)


def test_el_nombre_interno_del_zip_se_lee_de_su_lista(monkeypatch: pytest.MonkeyPatch) -> None:
    contenido = _zip(cualquier_nombre_v999__geojson=MINI.read_text(encoding="utf-8"),
                     LEEME__txt="no")
    lote = m.normaliza(Captura(contenido, "u", "application/zip", "zip", hf.sha256(contenido)))
    assert lote.version_ref["sha256"] == hf.sha256(contenido)
    assert lote.lindes


@pytest.mark.parametrize("ficheros", [{"a__txt": "x"}, {"a__geojson": "{}", "b__geojson": "{}"}])
def test_un_zip_sin_un_unico_geojson_no_se_adivina(ficheros: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="se espera un GeoJSON"):
        m.lee_zip(_zip(**ficheros))


# ── Fechas ────────────────────────────────────────────────────────────────────


def test_el_ano_cero_existe_y_las_filas_siguen_contiguas(lote: Lote) -> None:
    antes = linde(lote, "Roman Empire|-14|0").vigencia
    despues = linde(lote, "Roman Empire|1|5").vigencia
    # -14 astronómico es el 15 a. C.; acabar en el 0 (1 a. C.) es acabar donde empieza el año 1.
    assert antes.puntos() == tramo("0015-01-01 BC", "0001-01-01")
    assert despues.puntos() == tramo("0001-01-01", "0006-01-01")
    assert antes.precision == "year"


def test_el_final_es_exclusivo(lote: Lote) -> None:
    assert linde(lote, "Gabon|1961|2023").vigencia.puntos() == tramo("1961-01-01", "2024-01-01")
    assert linde(lote, "Gabon|2024|2024").vigencia.puntos() == tramo("2024-01-01", "2025-01-01")


@pytest.mark.parametrize(("desde", "hasta", "ini", "fin"), [
    (-1, -1, "0002-01-01 BC", "0001-01-01 BC"),
    (0, 0, "0001-01-01 BC", "0001-01-01"),
    (-3400, -3201, "3401-01-01 BC", "3201-01-01 BC"),
    (1, 1, "0001-01-01", "0002-01-01"),
])
def test_fechas_antes_de_cristo(desde: int, hasta: int, ini: str, fin: str) -> None:
    v = m.vigencia_filas(desde, hasta)
    assert v.puntos() == tramo(ini, fin)
    hf._valida_vigencia(v)  # ni año 0000 ni un rango vacío


def test_una_fila_de_un_solo_ano_no_es_un_rango_vacio(lote: Lote) -> None:
    v = linde(lote, "Eastern Roman Empire|395|395").vigencia
    assert v.puntos() == tramo("0395-01-01", "0396-01-01")


def test_la_vigencia_de_la_unidad_es_el_casco_de_sus_filas(lote: Lote) -> None:
    elam = unidad(lote, "Elam")
    assert elam.vigencia.puntos() == tramo("3201-01-01 BC", "2101-01-01 BC")
    # El casco cubre el hueco; las lindes, no.
    assert "-2700..-2201" in elam.nota
    assert linde(lote, "Elam|-3200|-2701").vigencia.end_latest == "2701-01-01 BC"
    assert linde(lote, "Elam|-2200|-2101").vigencia.start_earliest == "2201-01-01 BC"


def test_los_huecos_se_cuentan() -> None:
    lote = m.normaliza_features([fila("A", 100, 110), fila("A", 111, 120), fila("A", 200, 210),
                                 fila("A", 300, 310), fila("B", 1, 2)])
    assert unidad(lote, "A").nota.startswith("Sin filas en los años 121..199, 211..299.")
    assert lote.contadores["huecos_mismo_nombre"] == 2
    assert lote.contadores["unidades_con_huecos"] == 1


def test_el_ultimo_ano_de_los_datos_no_es_el_final_del_estado(lote: Lote) -> None:
    assert "2024 es el último año de los datos" in unidad(lote, "Gabon").nota
    assert "último año" not in unidad(lote, "Elam").nota


# ── Filas omitidas y rechazadas ───────────────────────────────────────────────


def test_relation_y_agrupaciones_van_al_informe_y_no_son_lindes(lote: Lote) -> None:
    claves = {u.clave for u in lote.unidades}
    rel = informe(lote, "(Alliance between Elam and Babylonia)|-1300|-1241")
    assert (rel.estado, rel.motivo, rel.unidad) == ("omitida", m.MOTIVO_RELATION, None)
    assert rel.detalle["components"] == ["Elam", "Babylonia"]
    assert "(Alliance between Elam and Babylonia)" not in claves

    grupo = informe(lote, "(British Empire)|1859|1859")
    assert (grupo.estado, grupo.motivo, grupo.unidad) == ("omitida", m.MOTIVO_AGRUPACION,
                                                          "(British Empire)")
    assert not [x for x in lote.lindes if x.unidad.startswith("(")]
    assert lote.contadores["omitidas:" + m.MOTIVO_RELATION] == 1
    assert lote.contadores["omitidas:" + m.MOTIVO_AGRUPACION] == 4


def test_una_agrupacion_es_una_unidad_sin_lindes_y_no_se_casa(lote: Lote) -> None:
    u = unidad(lote, "(British Empire)")
    assert "sin lindes propias" in u.nota
    assert ("wikidata_fuente", "Q8680") in {(c.scheme, c.code) for c in u.codigos}
    assert not evidencias(lote, "(British Empire)")
    assert not [p for p in lote.propuestas if p.unidad == "(British Empire)"]


@pytest.mark.parametrize(("f", "motivo"), [
    (fila(""), m.MOTIVO_SIN_NOMBRE),
    (fila(None), m.MOTIVO_SIN_NOMBRE),
    (fila("A", None, 3), m.MOTIVO_FECHAS),
    (fila("A", "-100", 3), m.MOTIVO_FECHAS),
    (fila("A", 1.5, 3), m.MOTIVO_FECHAS),
    (fila("A", 10, 3), m.MOTIVO_INVERTIDAS),
    (fila("A", -5000, -4000), m.MOTIVO_FUERA_DE_RANGO),
    (fila("A", Type="OTRA"), m.MOTIVO_TIPO),
])
def test_filas_omitidas_por_motivo(f: dict[str, Any], motivo: str) -> None:
    lote = m.normaliza_features([f, fila("B")])
    hf._valida_lote(m.FUENTE, lote)
    omitidas = [i for i in lote.informe if i.estado == "omitida"]
    assert [i.motivo for i in omitidas] == [motivo]
    assert lote.contadores["omitidas:" + motivo] == 1
    assert [u.clave for u in lote.unidades] == ["B"]


def test_solo_lo_que_cabe_en_date_entra_sin_acotar() -> None:
    # `fecha_pg` acotaría en silencio cualquier cosa anterior al 4700 a. C.
    lote = m.normaliza_features([fila("A", m.ANIO_MINIMO, -4000), fila("B", m.ANIO_MINIMO - 1, 1)])
    assert linde(lote, f"A|{m.ANIO_MINIMO}|-4000").vigencia.start_earliest == "4700-01-01 BC"
    assert informe(lote, f"B|{m.ANIO_MINIMO - 1}|1").motivo == m.MOTIVO_FUERA_DE_RANGO


def test_dos_filas_solapadas_del_mismo_nombre_no_se_pintan_las_dos() -> None:
    lote = m.normaliza_features([fila("A", 100, 120), fila("A", 110, 130), fila("A", 131, 140)])
    hf._valida_lote(m.FUENTE, lote)
    assert [x.locator for x in lote.lindes] == ["A|100|120", "A|131|140"]
    assert informe(lote, "A|110|130").motivo == m.MOTIVO_SOLAPE


def test_una_fila_repetida_no_rompe_el_locator_unico() -> None:
    lote = m.normaliza_features([fila("A", 100, 120), fila("A", 100, 120)])
    hf._valida_lote(m.FUENTE, lote)  # un locator repetido aborta
    assert informe(lote, "A|100|120#2").motivo == m.MOTIVO_SOLAPE


def test_una_geometria_irreparable_rechaza_su_fila_y_no_la_carga() -> None:
    # Dos puntos: GEOS ni la construye. Es la familia de los 13 de la v0.2.1 («Too few points»).
    roto = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}
    lote = m.normaliza_features([fila("A", 100, 110, geometry=roto), fila("A", 111, 120),
                                 fila("B", 1, 2, geometry=roto)])
    hf._valida_lote(m.FUENTE, lote)
    i = informe(lote, "A|100|110")
    assert (i.estado, i.unidad) == ("rechazada", "A")
    assert i.motivo.startswith(hf.MOTIVO_GEOM_ROTA)
    assert [x.locator for x in lote.lindes] == ["A|111|120"]
    # Sigue en el casco: la fuente dice que existió, aunque no se pueda dibujar.
    assert unidad(lote, "A").vigencia.start_earliest == "0100-01-01"
    # Una unidad a la que no le queda ninguna linde sigue ahí, y el informe dice por qué.
    assert unidad(lote, "B").vigencia.start_earliest == "0001-01-01"
    assert lote.contadores["unidades_base_sin_linde"] == 1
    assert lote.contadores["filas_rechazadas"] == 2


@pytest.mark.parametrize("vacia", [
    None,
    {"type": "Polygon", "coordinates": []},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 0]]]},  # sin superficie al repararla
])
def test_una_geometria_vacia_rechaza_su_fila(vacia: dict[str, Any] | None) -> None:
    lote = m.normaliza_features([fila("A", geometry=vacia), fila("B")])
    assert informe(lote, "A|100|120").motivo == hf.MOTIVO_GEOM_VACIA
    assert informe(lote, "A|100|120").estado == "rechazada"


def test_una_geometria_fuera_de_epsg_4326_se_rechaza() -> None:
    lejos = {"type": "Polygon", "coordinates": [[[200, 0], [201, 0], [201, 1], [200, 0]]]}
    lote = m.normaliza_features([fila("A", geometry=lejos)])
    assert informe(lote, "A|100|120").motivo.startswith(hf.MOTIVO_GEOM_ROTA)


def test_una_geometria_invalida_se_repara_y_se_cuenta() -> None:
    lazo = {"type": "Polygon", "coordinates": [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]]}
    lote = m.normaliza_features([fila("A", geometry=lazo)])
    assert linde(lote, "A|100|120").geom
    assert informe(lote, "A|100|120").estado == "cargada"
    assert lote.contadores["geometrias_reparadas"] == 1


def test_el_informe_cuadra_con_las_filas(lote: Lote) -> None:
    n = len(features())
    assert lote.contadores["filas_leidas"] == n
    assert len(lote.informe) == n
    assert {i.estado for i in lote.informe} == {"cargada", "omitida"}
    assert len({i.locator for i in lote.informe}) == n


# ── MemberOf y Seshat ─────────────────────────────────────────────────────────


def test_member_of_entre_unidades_con_las_filas_contiguas_en_un_tramo(lote: Lote) -> None:
    r = [x for x in lote.relaciones if x.sujeto == "British Raj"]
    assert len(r) == 1
    assert (r[0].objeto, r[0].tipo) == ("(British Empire)", "member_of")
    # 1859..1859 y 1860..1867: una relación, no dos.
    assert r[0].vigencia.puntos() == tramo("1859-01-01", "1868-01-01")
    assert r[0].src_ref == "cliopatria:member_of:British Raj|(British Empire)|1859"


def test_un_hueco_parte_la_relacion() -> None:
    grupo = fila("(G)", 1, 400, Components="A")
    lote = m.normaliza_features([grupo, fila("A", 10, 20, MemberOf="(G)"),
                                 fila("A", 30, 40, MemberOf="(G)")])
    hf._valida_lote(m.FUENTE, lote)
    assert [x.vigencia.start_earliest for x in lote.relaciones] == ["0010-01-01", "0030-01-01"]


def test_una_agrupacion_tambien_puede_ser_miembro(lote: Lote) -> None:
    r = next(x for x in lote.relaciones if x.sujeto == "(Kingdom of the Franks)")
    assert r.objeto == "(Merovingian Empire)"


def test_member_of_sin_destino_va_a_la_nota(lote: Lote) -> None:
    # «(Spanish Empire)» no está en la mini-instantánea.
    assert not [x for x in lote.relaciones if x.sujeto == "Spanish Empire"]
    assert "MemberOf sin unidad en esta versión: (Spanish Empire)." in unidad(
        lote, "Spanish Empire").nota
    assert lote.contadores["member_of_sin_destino"] == 2


def test_un_component_sin_member_of_se_cuenta() -> None:
    lote = m.normaliza_features([
        fila("(G)", 100, 120, Components="A;B"), fila("A", 100, 120, MemberOf="(G)"),
        fila("B", 100, 120)])
    assert lote.contadores["components_sin_member_of"] == 1
    # Un MemberOf de otro tiempo no cubre el Component.
    otro_tiempo = m.normaliza_features([
        fila("(G)", 100, 120, Components="A"), fila("A", 200, 220, MemberOf="(G)")])
    assert otro_tiempo.contadores["components_sin_member_of"] == 1


def test_member_of_varios_destinos_y_reflexivo() -> None:
    lote = m.normaliza_features([
        fila("(G)", 1, 400, Components="A"), fila("(H)", 1, 400, Components="A"),
        fila("A", 10, 20, MemberOf="(G);(H); (G)"),
        fila("(J)", 1, 400, Components="(J)", MemberOf="(J)")])
    assert sorted((x.sujeto, x.objeto) for x in lote.relaciones) == [("A", "(G)"), ("A", "(H)")]
    assert lote.contadores["member_of_reflexivo"] == 1


def test_seshat_solo_como_codigo_para_enlazar(lote: Lote) -> None:
    codigos = {(c.scheme, c.code) for c in unidad(lote, "Spanish Empire").codigos}
    assert {("seshat", "es_spanish_emp_2"), ("seshat", "es_spanish_emp_3")} <= codigos
    lista = m.normaliza_features([fila("A", SeshatID="dz_zayyanid_dyn;dz_tlemcen")])
    assert {c.code for c in lista.unidades[0].codigos if c.scheme == "seshat"} == {
        "dz_zayyanid_dyn", "dz_tlemcen"}


# ── Identidad: los QID ────────────────────────────────────────────────────────


def test_el_qid_declarado_siempre_se_guarda_y_nunca_como_wikidata(lote: Lote) -> None:
    for u in lote.unidades:
        assert not {c.scheme for c in u.codigos} - {"seshat", "wikidata_fuente"}
    assert ("wikidata_fuente", "Q148") in {
        (c.scheme, c.code) for c in unidad(lote, "Republic of China").codigos}
    assert ("wikidata_fuente", "Q350186") in {
        (c.scheme, c.code) for c in unidad(lote, "Denmark").codigos}


def test_un_qid_que_pasa_todo_es_evidencia(lote: Lote) -> None:
    [e] = evidencias(lote, "Gabon")
    assert (e.destino, e.metodo, e.relacion) == ("wikidata:Q1000", "qid_verificado", "misma")
    assert e.licencia == "CC-BY-4.0"  # el QID lo declara Cliopatria
    assert e.vigencia and e.vigencia.puntos() == tramo("1961-01-01", "2025-01-01")
    assert not [p for p in lote.propuestas if p.unidad == "Gabon"]


@pytest.mark.parametrize(("nombre", "qid", "enwiki"), [
    ("Republic of China", "Q148", "China"),
    ("Republic of Korea", "Q423", "North Korea"),
    ("Roman Empire", "Q12544", "Byzantine Empire"),
    ("Slovakia", "Q33946", "Czechoslovakia"),
])
def test_los_qid_malos_conocidos_son_sospechosos(lote: Lote, nombre: str, qid: str,
                                                 enwiki: str) -> None:
    assert not evidencias(lote, nombre)
    p = propuesta(lote, nombre)
    assert p.tipo == "qid_sospechoso"
    assert p.candidatos == [qid]
    assert p.evidencia["enwiki"] == enwiki
    assert {m.FALLO_ENWIKI, m.FALLO_COMPARTIDO} <= set(p.evidencia["fallos"])
    assert p.licencia == ""  # la de la fuente


def test_el_dueno_de_un_qid_compartido_tambien_es_duda_pero_se_senala(lote: Lote) -> None:
    p = propuesta(lote, "People's Republic of China")
    assert p.evidencia["fallos"] == [m.FALLO_COMPARTIDO]
    assert p.evidencia["compartido_con"] == ["Republic of China"]
    assert p.evidencia["unico_cuyo_wikipedia_coincide"] is True
    assert "unico_cuyo_wikipedia_coincide" not in propuesta(lote, "Republic of China").evidencia
    assert not evidencias(lote, "People's Republic of China")


@pytest.mark.parametrize(("nombre", "fallo"), [
    ("Denmark", m.FALLO_PERSONA),
    ("House of Savoy", m.FALLO_FAMILIA),
    ("Aquitaine", m.FALLO_VIGENCIA),
])
def test_cada_validacion_rechaza_por_si_sola(lote: Lote, nombre: str, fallo: str) -> None:
    assert fallo in propuesta(lote, nombre).evidencia["fallos"]
    assert not evidencias(lote, nombre)


def test_la_evidencia_vale_solo_para_las_filas_que_coinciden(lote: Lote) -> None:
    # Spanish Empire de 1815 lleva Wikipedia=«History of Spain (1808–1874)» y el mismo QID.
    [e] = evidencias(lote, "Spanish Empire")
    assert e.destino == "wikidata:Q80702"
    assert e.vigencia and e.vigencia.end_latest == "1803-01-01"


def test_las_filas_sin_qid_no_entran_en_la_evidencia(lote: Lote) -> None:
    [e] = evidencias(lote, "Timurid Empire")
    assert e.vigencia and e.vigencia.puntos() == tramo("1487-01-01", "1497-01-01")


def test_dos_qid_de_un_mismo_nombre_son_dos_tramos() -> None:
    lote = m.normaliza_features(
        [fila("A", 793, 799, Wikidata="Q1", Wikipedia="Uno"),
         fila("A", 800, 805, Wikidata="Q2", Wikipedia="Dos")],
        catalogo={**_qid("Q1", "Uno"), **_qid("Q2", "Dos")})
    tramos = {e.destino: e.vigencia.puntos() for e in evidencias(lote, "A") if e.vigencia}
    assert tramos == {"wikidata:Q1": tramo("0793-01-01", "0800-01-01"),
                      "wikidata:Q2": tramo("0800-01-01", "0806-01-01")}


def _qid(qid: str, enwiki: str = "A", p31: frozenset[str] = frozenset(), p571: int | None = None,
         p576: int | None = None) -> dict[str, m.EntradaWikidata]:
    return {qid: m.EntradaWikidata(qid, enwiki, p31, p571, p576)}


def _una(qid: str, p31: Iterable[str] = (), desde: int = 100, hasta: int = 120,
         p571: int | None = None, p576: int | None = None) -> Lote:
    """Una fila cuyo Wikipedia coincide con su QID, que no comparte: solo queda lo que se prueba."""
    return m.normaliza_features([fila("A", desde, hasta, Wikidata=qid, Wikipedia="A")],
                                catalogo=_qid(qid, "A", frozenset(p31), p571, p576))


def test_una_familia_no_es_evidencia_aunque_tambien_sea_un_estado() -> None:
    for p31 in ({"Q8436"}, {"Q13417114"}, {"Q8436", "Q3024240"}):
        lote = _una("Q7", p31)
        assert propuesta(lote, "A").evidencia["fallos"] == [m.FALLO_FAMILIA]
        assert not evidencias(lote, "A")


def test_la_duda_lleva_lo_que_dice_wikidata() -> None:
    lote = _una("Q7", {"Q5"}, p571=90, p576=130)
    e = propuesta(lote, "A").evidencia
    assert (e["enwiki"], e["p31"], e["p571"], e["p576"]) == ("A", ["Q5"], 90, 130)
    assert e["anios"] == [100, 120]


def test_el_dueno_de_un_qid_compartido_solo_se_senala_si_no_falla_nada_mas() -> None:
    # Nadie más coincide con el enwiki, pero la propia A tampoco: no es «la dueña» de nada.
    lote = m.normaliza_features([fila("A", Wikidata="Q7", Wikipedia="Otro"),
                                 fila("B", Wikidata="Q7", Wikipedia="Otro más")],
                                catalogo=_qid("Q7", "Enwiki"))
    assert "unico_cuyo_wikipedia_coincide" not in propuesta(lote, "A").evidencia
    # Y si las dos coinciden, tampoco se puede señalar a una.
    dos = m.normaliza_features([fila("A", Wikidata="Q7", Wikipedia="A"),
                                fila("B", Wikidata="Q7", Wikipedia="A")],
                               catalogo=_qid("Q7", "A"))
    assert "unico_cuyo_wikipedia_coincide" not in propuesta(dos, "A").evidencia


@pytest.mark.parametrize(("nombre", "qid", "desde", "hasta"), [
    # Cumplían enwiki, persona, familia, vigencia y no compartido: el campo Wikipedia está igual de
    # mal que el QID.
    ("Barghawata Conference", "Q7903", 793, 1065),       # Casablanca
    ("Commune of the Zealots", "Q17151", 1344, 1351),    # Tesalónica
    ("Sacred Band of Thebes", "Q5760", -366, -351),      # Tebas
    ("County of Barcelona", "Q7038", 898, 1168),         # Gerona
    ("Guayaquil Junta", "Q5334383", 1812, 1813),         # una guerra
    ("Anti-Kuomintang Coalition", "Q717809", 1930, 1931),  # otra guerra
    ("Mexican Monarchists", "Q15984928", 1864, 1864),    # un partido
    ("Georgia", "Q4962", 567, 2024),                     # una página de desambiguación
    ("Kingdom of Great Britain", "Q23666", 1709, 2024),  # la isla
    ("Livonian Conference", "Q33698", 1422, 1563),       # una lengua
    ("Sultanate of Bone", "Q43292", 1512, 1858),         # el título de sultán
    ("Heian Japan", "Q193292", 793, 1187),               # un periodo
    ("Norman England", "Q200485", 1072, 1168),           # una conquista
])
def test_lo_que_no_es_una_unidad_politica_no_es_evidencia(nombre: str, qid: str, desde: int,
                                                          hasta: int) -> None:
    cat = m.catalogo_wikidata()
    lote = m.normaliza_features([fila(nombre, desde, hasta, Wikidata=qid,
                                      Wikipedia=cat[qid].enwiki)], catalogo=cat)
    assert not evidencias(lote, nombre)
    assert propuesta(lote, nombre).evidencia["fallos"] == [m.FALLO_NO_POLITICA]
    assert "no es una unidad política" in propuesta(lote, nombre).motivo


@pytest.mark.parametrize(("nombre", "qid", "desde", "hasta"), [
    ("Teotihuacan", "Q172613", -50, 704),         # un yacimiento: es la polity de que se dispone
    ("Free City of Hamburg", "Q1055", 1814, 1870),  # ciudad, y también ciudad-Estado
    ("Tenochtitlan", "Q13695", 1326, 1428),
    ("Vichy France", "Q69808", 1940, 1943),       # «traslado de capital», y también país histórico
    ("Achaemenid Empire", "Q389688", -550, -330),  # «periodo», y también país histórico
    ("Goths", "Q42193", 30, 206),                 # Name que es un pueblo: el QID es ese pueblo
    ("Principality of Wallachia", "Q171393", 1314, 1858),  # solo «región histórica»
])
def test_lo_que_tambien_es_una_unidad_politica_pasa(nombre: str, qid: str, desde: int,
                                                    hasta: int) -> None:
    cat = m.catalogo_wikidata()
    lote = m.normaliza_features([fila(nombre, desde, hasta, Wikidata=qid,
                                      Wikipedia=cat[qid].enwiki)], catalogo=cat)
    assert [e.destino for e in evidencias(lote, nombre)] == [f"wikidata:{qid}"]


def test_las_clases_que_descartan_y_las_que_salvan_no_se_pisan() -> None:
    assert not m.P31_NO_POLITICA & m.P31_UNIDAD_POLITICA
    assert not (m.P31_NO_POLITICA | m.P31_UNIDAD_POLITICA) & (m.P31_PERSONA | m.P31_FAMILIA)
    # «Dinastía» sigue sin descartar: son 111 QID, casi todos los Estados de los que se habla.
    assert "Q164950" not in m.P31_NO_POLITICA


def test_una_clase_que_descarta_con_una_que_salva() -> None:
    assert propuesta(_una("Q7", {"Q515"}), "A").evidencia["fallos"] == [m.FALLO_NO_POLITICA]
    assert not [p for p in _una("Q7", {"Q515", "Q133442"}).propuestas if p.unidad == "A"]


@pytest.mark.parametrize(("nombre", "qid", "desde", "hasta"), [
    # Entraban por los ±100 años de antes, y son otra cosa.
    ("Southern Liang", "Q1069868", 397, 413),      # la dinastía Liang de 502-587
    ("Republic of Baden", "Q690821", 1849, 1852),  # la de 1918-1945
    ("British East Africa", "Q876185", 1961, 1972),  # el protectorado de 1895-1920
    ("People's Republic of Zanzibar", "Q157535", 1856, 1889),  # la de 1964
])
def test_vigencias_que_no_se_tocan_ni_de_cerca(nombre: str, qid: str, desde: int,
                                               hasta: int) -> None:
    cat = m.catalogo_wikidata()
    lote = m.normaliza_features([fila(nombre, desde, hasta, Wikidata=qid,
                                      Wikipedia=cat[qid].enwiki)], catalogo=cat)
    assert not evidencias(lote, nombre)
    assert propuesta(lote, nombre).evidencia["fallos"] == [m.FALLO_VIGENCIA]


def test_lo_que_solo_entra_por_la_tolerancia_es_posible_y_lo_dice() -> None:
    # Palmyrene Empire 261-269 con Q877875, que Wikidata fecha en 270-273: un año, el mismo Estado.
    [cerca] = evidencias(_una("Q7", p571=125), "A")
    assert cerca.confidence == "possible"
    assert "5 años" in cerca.texto
    [dentro] = evidencias(_una("Q7", p571=120), "A")
    assert dentro.confidence == "probable"
    assert "años de" not in dentro.texto


def test_la_vigencia_se_mide_en_las_filas_para_las_que_vale_la_evidencia() -> None:
    # Con todas sus filas, A toca [100, 120]; las que coinciden con el enwiki están 380 años lejos.
    lote = m.normaliza_features(
        [fila("A", 100, 120, Wikidata="Q7", Wikipedia="Otro"),
         fila("A", 500, 520, Wikidata="Q7", Wikipedia="A")],
        catalogo=_qid("Q7", "A", p571=100, p576=120))
    assert not evidencias(lote, "A")
    assert propuesta(lote, "A").evidencia["fallos"] == [m.FALLO_VIGENCIA]


def test_la_evidencia_no_dice_mas_de_lo_que_se_ha_comprobado(lote: Lote) -> None:
    [e] = evidencias(lote, "Gabon")
    assert "coherente con Wikipedia y Wikidata" in e.texto
    assert "verificado" not in e.texto


def test_un_qid_fuera_del_catalogo_no_se_da_por_bueno() -> None:
    lote = m.normaliza_features([fila("A", Wikidata="Q7", Wikipedia="A")], catalogo={})
    assert propuesta(lote, "A").evidencia["fallos"] == [m.FALLO_SIN_CATALOGO]


def test_un_qid_sin_enwiki_no_coincide_con_nada() -> None:
    lote = m.normaliza_features([fila("A", Wikidata="Q7")], catalogo=_qid("Q7", ""))
    assert propuesta(lote, "A").evidencia["fallos"] == [m.FALLO_ENWIKI]


def test_un_qid_con_forma_rara_no_se_guarda() -> None:
    lote = m.normaliza_features([fila("A", Wikidata="fca6a6e2")], catalogo={})
    assert lote.contadores["qid_con_forma_rara"] == 1
    assert not lote.unidades[0].codigos


@pytest.mark.parametrize(("desde", "hasta", "p571", "p576", "ok"), [
    (100, 120, None, None, True),    # sin fechas no hay nada que contradiga
    (100, 120, 100, 120, True),
    (100, 120, 145, None, True),     # empieza 25 años después de acabar la unidad: cabe
    (100, 120, 146, None, False),
    (100, 120, None, 75, True),      # acabó 25 años antes de que empezara la unidad: cabe
    (101, 120, None, 75, False),
    (1973, 2024, -2500, -609, False),  # Syria con Q41137, el Imperio asirio
])
def test_tolerancia_de_vigencia(desde: int, hasta: int, p571: int | None, p576: int | None,
                                ok: bool) -> None:
    e = m.EntradaWikidata("Q7", "A", frozenset(), p571, p576)
    assert m._vigencia_compatible(desde, hasta, e) is ok


@pytest.mark.parametrize(("a", "b"), [
    ("Republic of China (1912–1949)", "Republic of China (1912-1949)"),
    ("Kuru_Kingdom", "Kuru kingdom"),
    ("French colonial empire ", "French colonial empire"),
])
def test_titulos_iguales(a: str, b: str) -> None:
    assert m.normaliza_titulo(a) == m.normaliza_titulo(b)


def test_titulos_distintos() -> None:
    assert m.normaliza_titulo("Han (state)") != m.normaliza_titulo("Hán (state)")


def test_la_duda_solo_nombra_el_qid_declarado() -> None:
    # Si nombrara Q214, `resuelve_identidad` no dejaría casar por nombre con la polity buena.
    cat = {**_qid("Q33946", "Czechoslovakia"), **_qid("Q214", "Slovakia")}
    lote = m.normaliza_features([fila("Slovakia", Wikidata="Q33946", Wikipedia="Slovakia")],
                                catalogo=cat)
    p = propuesta(lote, "Slovakia")
    assert p.candidatos == ["Q33946"]
    assert p.evidencia["qid_por_wikipedia"] == ["Q214"]


# ── El catálogo de Wikidata ───────────────────────────────────────────────────


def _reclamo(propiedad: str, valor: Any, rank: str = "normal", snak: str = "value") -> dict:
    principal: dict[str, Any] = {"snaktype": snak, "property": propiedad}
    if snak == "value":
        principal["datavalue"] = {"value": valor}
    return {"mainsnak": principal, "rank": rank}


def test_reducir_entidades() -> None:
    entidad = {
        "id": "Q12", "sitelinks": {"enwiki": {"title": "Algo, con coma"}},
        "claims": {
            "P31": [_reclamo("P31", {"id": "Q5"}), _reclamo("P31", {"id": "Q3024240"}),
                    _reclamo("P31", {"id": "Q999999999"})],
            "P571": [_reclamo("P571", {"time": "+1956-04-07T00:00:00Z"}),
                     _reclamo("P571", {"time": "-0031-00-00T00:00:00Z"}),
                     _reclamo("P571", {"time": "-0999-00-00T00:00:00Z"}, rank="deprecated"),
                     _reclamo("P571", None, snak="somevalue")],
            "P576": [_reclamo("P576", {"time": "+0987-00-00T00:00:00Z"})],
        }}
    sin_nada = {"id": "Q3"}
    [a, b] = m.reduce_entidades([entidad, sin_nada])
    assert a == m.EntradaWikidata("Q3")
    # Del P31 solo queda lo que decide algo: «país histórico» sí, y Q999999999 no.
    assert b == m.EntradaWikidata("Q12", "Algo, con coma", frozenset({"Q5", "Q3024240"}), -31, 987)


def test_el_catalogo_ida_y_vuelta(tmp_path: Path) -> None:
    f = tmp_path / "w.csv"
    entradas = [m.EntradaWikidata("Q3"),
                m.EntradaWikidata("Q12", "Algo, con coma", frozenset({"Q5", "Q8436"}), -31, 987)]
    assert m.escribe_catalogo(entradas, f, "2026-11-04") == 2
    assert "2026-11-04" in f.read_text(encoding="utf-8").splitlines()[0]
    assert m.catalogo_wikidata(f) == {x.qid: x for x in entradas}


def test_regenerar_el_catalogo_desde_las_descargas(tmp_path: Path) -> None:
    (tmp_path / "wd_qchunk_aa.json").write_text(json.dumps({"entities": {"Q3": {"id": "Q3"}}}))
    (tmp_path / "wd_qchunk_ab.json").write_text(json.dumps({"entities": {"Q1": {"id": "Q1"}}}))
    (tmp_path / "otro.json").write_text("no es de aquí")
    destino = tmp_path / "w.csv"
    assert m.regenera_catalogo(tmp_path, destino, "2026-11-04") == 2
    assert list(m.catalogo_wikidata(destino)) == ["Q1", "Q3"]


def test_el_catalogo_de_git_tiene_todo_lo_de_la_mini_instantanea() -> None:
    cat = m.catalogo_wikidata()
    assert len(cat) == 1420
    assert cat["Q148"].enwiki == "China"
    assert cat["Q202266"].p31 == frozenset({"Q5"})
    qids = {f["properties"]["Wikidata"] for f in features()} - {""}
    assert qids <= set(cat)


def test_el_catalogo_de_git_dice_de_donde_sale() -> None:
    cabecera = m.CATALOGO_WIKIDATA.read_text(encoding="utf-8").splitlines()[:3]
    assert "CC0" in cabecera[0]
    assert "catalogo-wikidata" in cabecera[2]


# ── Slugs y cruces de ChronoAtlas ─────────────────────────────────────────────


@pytest.mark.parametrize(("nombre", "slug"), [
    ("Republic of China", "republic-of-china"),
    ("Democratic People's Republic of Korea", "democratic-people-s-republic-of-korea"),
    ("Hán", "han"),
    ("Đại Việt", "ai-viet"),                 # la Đ no se descompone: la quita su expresión
    ("Abbasid Caliphate/Buyid Dynasty", "abbasid-caliphate-buyid-dynasty"),
])
def test_slug_como_import_cliopatria(nombre: str, slug: str) -> None:
    assert m.slug_chronoatlas(nombre) == slug


def test_han_y_han_colisionan_y_solo_con_los_nombres_base(lote: Lote) -> None:
    slugs = lote.extra["slugs"]
    assert slugs["han"] == ["Han", "Hán"]
    assert "eighteen-kingdoms" not in slugs
    assert slugs["republic-of-china"] == ["Republic of China"]


def _cruce(origen: str = "cliopatria-a", destino: str = "wikidata:Q7", **kw: Any) -> m.Cruce:
    kw.setdefault("tipo", "same-state")
    return m.Cruce(origen, destino, por_que="Mismo nombre.", version="4df9d52", **kw)


def test_cruces_a_evidencias() -> None:
    r = m.evidencias_de_cruces([
        _cruce(),
        _cruce(destino="ohm_relation:12", revisado=True, desde="1919-05-01", hasta="1947"),
        _cruce(tipo="dependency"),
        _cruce("cliopatria-ya-no-existe"),
        _cruce("cliopatria-han"),
        _cruce(destino="north-korea-1948-1953"),
        _cruce(tipo="otra-cosa"),
        _cruce(desde="ayer"),
    ], {"a": ["A"], "han": ["Han", "Hán"]})
    assert {k: v for k, v in r.contadores.items()} == {
        "cruces_leidos": 8, "cruces_usados": 3, "cruces_slug_perdido": 1, "cruces_slug_ambiguo": 1,
        "cruces_destino_sin_resolver": 1, "cruces_tipo_desconocido": 1, "cruces_fecha_ilegible": 1}
    a, b, c = r.evidencias
    assert (a.unidad, a.destino, a.metodo, a.relacion) == ("A", "wikidata:Q7", "cruce_chronoatlas",
                                                           "misma")
    assert (a.licencia, a.confidence, a.vigencia) == ("CC-BY-4.0", "possible", None)
    assert a.texto == "ChronoAtlas 4df9d52: Mismo nombre."
    assert b.confidence == "probable"
    assert b.vigencia == Vigencia("1919-05-01", "1919-05-01", "1947-01-01", "1947-01-01", "day")
    assert c.relacion == "dependencia_de"


def test_un_cruce_abierto_por_un_lado() -> None:
    r = m.evidencias_de_cruces([_cruce(hasta="-0040")], {"a": ["A"]})
    assert r.evidencias[0].vigencia == Vigencia(None, None, "0041-01-01 BC", "0041-01-01 BC", "day")
    hf._valida_vigencia(r.evidencias[0].vigencia)


def _ev(destino: str, metodo: str, v: Vigencia | None = None) -> EvidenciaIdentidad:
    return EvidenciaIdentidad("A", destino, metodo, f"por {metodo}", vigencia=v)


def _siempre(ev: EvidenciaIdentidad, destino: str) -> hf._Tramo:
    return hf._Tramo()


def test_un_cruce_que_contradice_al_qid_lo_decide_una_persona() -> None:
    lote = Lote(identidad=[_ev("wikidata:Q1", "qid_verificado"),
                           _ev("wikidata:Q2", "cruce_chronoatlas"),
                           EvidenciaIdentidad("B", "wikidata:Q1", "qid_verificado", "otra")])
    c: Counter = Counter()
    m._quita_contradicciones(lote, {"wikidata:Q1": ["p1"], "wikidata:Q2": ["p2"]}, _siempre, c)
    assert [e.unidad for e in lote.identidad] == ["B"]
    [p] = lote.propuestas
    assert (p.unidad, p.tipo, p.candidatos) == ("A", "cruce_contradictorio",
                                                ["wikidata:Q1", "wikidata:Q2"])
    assert c["cruces_contradictorios"] == 1


def test_un_cruce_que_llega_a_la_misma_polity_no_contradice_nada() -> None:
    lote = Lote(identidad=[_ev("wikidata:Q1", "qid_verificado"),
                           _ev("ohm_relation:9", "cruce_chronoatlas")])
    m._quita_contradicciones(lote, {"wikidata:Q1": ["p1"], "ohm_relation:9": ["p1"]}, _siempre,
                             Counter())
    assert len(lote.identidad) == 2
    assert not lote.propuestas


@pytest.mark.parametrize(("tramo_qid", "tramo_cruce", "contradice"), [
    ((0, 100), (100, 200), False),   # A y su sucesora B: final exclusivo, no se tocan
    ((0, 100), (99, 200), True),
    ((0, 0), (0, 200), False),       # el QID no llega a tener tramo: `resuelve_identidad` lo dirá
])
def test_lo_que_decide_es_el_tramo_de_cada_polity(tramo_qid: tuple[int, int],
                                                  tramo_cruce: tuple[int, int],
                                                  contradice: bool) -> None:
    # Los cruces no traen fechas (los 27 de hoy, ninguno): lo que acota son las polities.
    tramos = {"p1": hf._Tramo(*tramo_qid), "p2": hf._Tramo(*tramo_cruce)}
    lote = Lote(identidad=[_ev("wikidata:Q1", "qid_verificado"),
                           _ev("wikidata:Q2", "cruce_chronoatlas")])
    c: Counter = Counter()
    m._quita_contradicciones(lote, {"wikidata:Q1": ["p1"], "wikidata:Q2": ["p2"]},
                             lambda ev, destino: tramos[destino], c)
    assert c["cruces_contradictorios"] == int(contradice)
    assert len(lote.identidad) == (0 if contradice else 2)


def test_un_qid_en_duda_con_un_cruce_al_mismo_destino_lo_dice() -> None:
    def duda(unidad: str, qid: str) -> hf.Propuesta:
        return hf.Propuesta(unidad, "qid_sospechoso", "m", [qid], {"qid": qid})

    lote = Lote(
        identidad=[EvidenciaIdentidad("A", "ohm_relation:9", "cruce_chronoatlas", "x"),
                   EvidenciaIdentidad("B", "wikidata:Q2", "cruce_chronoatlas", "x"),
                   EvidenciaIdentidad("C", "wikidata:Q1", "cruce_chronoatlas", "x",
                                      relacion="dependencia_de")],
        propuestas=[duda("A", "Q1"), duda("B", "Q1"), duda("C", "Q1"),
                    hf.Propuesta("A", "casamiento_dudoso", "m", ["Q1"], {})])
    c: Counter = Counter()
    m._anota_dudas_con_cruce(lote, {"wikidata:Q1": ["p1"], "ohm_relation:9": ["p1"],
                                    "wikidata:Q2": ["p2"]}, c)
    a, b, otro_tipo, otra_relacion = (lote.propuestas[0], lote.propuestas[1], lote.propuestas[3],
                                      lote.propuestas[2])
    assert a.evidencia["cruce_al_mismo_destino"] == ["ohm_relation:9"]
    assert "cruce_al_mismo_destino" not in b.evidencia        # otra polity
    assert "cruce_al_mismo_destino" not in otro_tipo.evidencia
    assert "cruce_al_mismo_destino" not in otra_relacion.evidencia
    assert c["qid_en_duda_con_cruce_al_mismo_destino"] == 1


def test_el_adaptador_esta_registrado() -> None:
    assert hf.adaptador("cliopatria") is m
    assert re.fullmatch(r"cliopatria:.+", f"cliopatria:{m.SOURCE_ID}")
