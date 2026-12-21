"""La carga de ChronoAtlas contra Postgres de verdad: eventos, fichas, cruces e identidad.

Se salta sin `DATAMAPS_TEST_DB` (la CI no tiene BD). Como `test_hist_fuentes_db.py`, no vacía nada
ni confirma nada: corre entera dentro de UNA transacción que acaba en ROLLBACK, y vale en cualquier
BD en la 160 cuya interpretación `chronoatlas` esté vacía (si no lo está, falla y lo dice).
Las polities de defecto son de juguete, con códigos que no existen (Q9009…, relaciones 900…).
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
import tarfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import psycopg
import pytest

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.sources import chronoatlas as ca

DSN = os.environ.get("DATAMAPS_TEST_DB")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DB (integracion con BD)")

FIX = Path(__file__).parent / "fixtures" / "chronoatlas"
TIPOS = {
    "alfa-tratado-1931": ("treaty", ""),
    "beta-idus-44ac": ("battle", ""),
    "gamma-anio-cero": ("war", ""),
    "kappa-intervalo": ("war", ""),
    "iota-participante-raro": ("treaty", ""),
    "delta-sin-fuentes": ("treaty", ""),
    "epsilon-fecha-rota": ("treaty", ""),
    "zeta-remoto": ("treaty", ""),
    "theta-yaml-raro": ("treaty", ""),
}
TABLAS = ("hist.polity", "hist.territory", "hist.tie", "hist.entity_name", "hist.entity_code",
          "hist.assertion", "hist.source", "hist.event", "hist.event_participant",
          "hist.fuente_informe", "hist.equivalencia", "staging.hist_cruce",
          "staging.hist_identidad_propuesta", "raw.raw_documents", "public.entities")


class _Conexion:
    """`commit`/`rollback` como savepoints de una transacción exterior (test_hist_fuentes_db)."""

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


def _recuentos(c: psycopg.Connection) -> dict[str, int]:
    with c.cursor() as cur:
        out = {}
        for t in TABLAS:
            cur.execute(f"SELECT count(*) FROM {t}")
            out[t] = cur.fetchone()[0]
    c.rollback()
    return out


@pytest.fixture(scope="module")
def _antes() -> Iterator[None]:
    """Comprueba de verdad, con otra conexión, que el módulo entero no deja rastro."""
    with psycopg.connect(DSN) as c:
        antes = _recuentos(c)
    yield
    with psycopg.connect(DSN) as c:
        assert _recuentos(c) == antes


@pytest.fixture()
def conn(_antes: None) -> Iterator[_Conexion]:
    with psycopg.connect(DSN) as real:
        with real.cursor() as cur:
            cur.execute("""SELECT count(*) FROM hist.interpretation_assertion ia
                             JOIN hist.interpretation i ON i.id = ia.interpretation_id
                            WHERE i.key = 'chronoatlas'""")
            if cur.fetchone()[0]:
                pytest.fail("la interpretación chronoatlas no está vacía en esta BD")
        try:
            yield _Conexion(real)
        finally:
            real.rollback()


@pytest.fixture()
def fijado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un catálogo y un tar del fixture. Da la ruta del tar."""
    rutas = sorted(str(p.relative_to(FIX)) for p in FIX.rglob("*")
                   if p.is_file() and p.parent != FIX)
    cat = tmp_path / "ficheros.csv"
    with cat.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(("ruta", "sha256", "bytes", "licencia", "uso"))
        for r in rutas:
            b = (FIX / r).read_bytes()
            lic = ("CC-BY-4.0" if "/cliopatria/" in r
                   else "CC-BY-NC-SA-4.0" if "/cshapes-2-0/" in r else "CC0-1.0")
            w.writerow((r, hashlib.sha256(b).hexdigest(), len(b), lic, "x"))
    tar = tmp_path / "c.tar"
    with tarfile.open(tar, "w") as t:
        for r in rutas:
            b = (FIX / r).read_bytes()
            info = tarfile.TarInfo(r)
            info.size = len(b)
            t.addfile(info, io.BytesIO(b))
    monkeypatch.setattr(ca, "CSV_FICHEROS", cat)
    monkeypatch.setattr(ca, "TIPOS_EVENTO", TIPOS)
    # Las fichas del fixture imitan a las de verdad: un volumen de dominio público y un informe sin
    # licencia (186: cada ficha cuelga de una fuente del registro).
    fichas = tmp_path / "fichas_fuente.csv"
    fichas.write_text("patron,raw_source_id,nota\nlibro-*,frus_office_historian,x\n"
                      "doc-dos,appeal_lytton,x\n", encoding="utf-8")
    monkeypatch.setattr(ca, "CSV_FICHAS_FUENTE", fichas)
    return tar


def _ejecuta(c: _Conexion, tar: Path, tmp_path: Path, **kw: Any) -> Any:
    return hf.ejecuta("chronoatlas", c, None, archivo=tar, cache_dir=tmp_path, **kw)


def uno(c: _Conexion, sql: str, *params: Any) -> Any:
    with c.cursor() as cur:
        cur.execute(sql, params or None)
        return cur.fetchone()[0]


def filas(c: _Conexion, sql: str, *params: Any) -> list[tuple]:
    with c.cursor() as cur:
        cur.execute(sql, params or None)
        return cur.fetchall()


def polity_defecto(c: _Conexion, nombre: str, *codigos: tuple[str, str]) -> str:
    """Una polity de la interpretación por defecto, con los códigos dados, como las de OHM."""
    with c.cursor() as cur:
        cur.execute("SELECT id FROM hist.assertion WHERE locator = 'prueba: defecto'")
        fila = cur.fetchone()
        if fila:
            asrt = fila[0]
        else:
            cur.execute("""INSERT INTO hist.assertion (locator, note)
                           VALUES ('prueba: defecto', 'prueba') RETURNING id""")
            asrt = cur.fetchone()[0]
            cur.execute("""INSERT INTO hist.interpretation_assertion
                                  (interpretation_id, assertion_id)
                           SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('polity') RETURNING id")
        pid = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.polity (entity_id, start_earliest, start_latest,
                              end_earliest, end_latest, assertion_id)
                       VALUES (%s, '1800-01-01', '1800-01-01', NULL, NULL, %s)""", (pid, asrt))
        cur.execute("""INSERT INTO hist.entity_name (entity_id, name, lang, is_primary,
                              assertion_id) VALUES (%s, %s, 'en', true, %s)""", (pid, nombre, asrt))
        for i, (scheme, code) in enumerate(codigos):
            cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                                  assertion_id) VALUES (%s, %s, %s, %s, %s)""",
                        (pid, scheme, code, i == 0, asrt))
    return str(pid)


def mundo(c: _Conexion) -> dict[str, str]:
    """Las polities de defecto a las que apuntan las del fixture."""
    return {
        "alfa": polity_defecto(c, "Alfa OHM", ("wikidata", "Q900900001"),
                               ("ohm_relation", "900001"), ("ohm_relation", "900002")),
        "beta": polity_defecto(c, "Beta OHM", ("ohm_relation", "900003")),
    }


def foto(c: _Conexion) -> dict[str, Any]:
    """Todo lo que deja la carga, sin ids generados."""
    interp = "(SELECT id FROM hist.interpretation WHERE key = 'chronoatlas')"
    return {
        "eventos": sorted(filas(c, f"""
            SELECT cod.code, e.event_kind, e.start_earliest::text, e.start_latest::text,
                   e.end_earliest::text, e.end_latest::text, e."precision", e.note, a.locator,
                   s.title
              FROM hist.event e
              JOIN hist.assertion a ON a.id = e.assertion_id
              JOIN hist.source s ON s.entity_id = a.source_id
              JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
              JOIN hist.entity_code cod ON cod.entity_id = e.entity_id
                                       AND cod.scheme = 'chronoatlas'
             WHERE ia.interpretation_id = {interp}""")),
        "titulos": sorted(filas(c, f"""
            SELECT n.name, n.lang, n.is_primary FROM hist.entity_name n
              JOIN hist.event e ON e.entity_id = n.entity_id
              JOIN hist.interpretation_assertion ia ON ia.assertion_id = e.assertion_id
             WHERE ia.interpretation_id = {interp}""")),
        "participantes": sorted(filas(c, f"""
            SELECT cod.code, pc.code, ep.role, ep.note FROM hist.event_participant ep
              JOIN hist.event e ON e.entity_id = ep.event_id
              JOIN hist.interpretation_assertion ia ON ia.assertion_id = e.assertion_id
              JOIN hist.entity_code cod ON cod.entity_id = e.entity_id
                                       AND cod.scheme = 'chronoatlas'
              JOIN hist.entity_code pc ON pc.entity_id = ep.participant_id AND pc.is_primary
             WHERE ia.interpretation_id = {interp}""")),
        "citas": sorted(filas(c, f"""
            SELECT s.title, a.locator, a.note FROM hist.assertion a
              JOIN hist.source s ON s.entity_id = a.source_id
              JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
             WHERE ia.interpretation_id = {interp} AND s.source_kind = 'bibliography'""")),
        "fichas": sorted(filas(c, """
            SELECT title, author, published_year, url, license, attribution, note FROM hist.source
             WHERE source_kind = 'bibliography' AND note LIKE 'chronoatlas:%'""")),
        "cruces": sorted(filas(c, """
            SELECT dataset, ref_origen, ref_destino, tipo, desde, hasta, por_que, revisado,
                   licencia, version, fichero
              FROM staging.hist_cruce WHERE raw_source_id = 'chronoatlas'""")),
        "equivalencias": sorted(filas(c, f"""
            SELECT pc.code, q.destino_id::text, q.relacion, q.metodo, q.confidence,
                   q.licencia_evidencia
              FROM hist.equivalencia q
              JOIN hist.entity_code pc ON pc.entity_id = q.polity_id AND pc.is_primary
             WHERE q.interpretation_id = {interp}""")),
    }


def _sin_cambios(c: Any) -> bool:
    return hf.cambios(c) == {} and ca.cambios_extra(c) == {}


# ── Primera carga ─────────────────────────────────────────────────────────────


def test_la_primera_carga_deja_eventos_fichas_y_cruces(conn: _Conexion, fijado: Path,
                                                       tmp_path: Path) -> None:
    mundo(conn)
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["eventos_nuevos"] == 5 and c["fichas_nuevas"] == 2 and c["cruces_nuevos"] == 6
    assert c["unidades_nuevas"] == 2 and c["lindes_nuevas"] == 0
    f = foto(conn)
    por_evento = {x[0]: x for x in f["eventos"]}
    # Antes de Cristo, y con el final exclusivo.
    beta = por_evento["beta-idus-44ac"]
    assert beta[2:6] == ("0044-03-15 BC", "0044-03-15 BC", "0044-03-16 BC", "0044-03-16 BC")
    assert por_evento["gamma-anio-cero"][2] == "0001-01-01 BC"
    assert por_evento["gamma-anio-cero"][5] == "0001-01-01"
    # Cada evento, con la afirmación de la ficha que corresponde y su locator.
    alfa = por_evento["alfa-tratado-1931"]
    assert alfa[8] == "alfa-tratado-1931: document 1, p. 1"
    assert alfa[9] == "The Fictional Papers, Volume I"
    assert ("Alfa–Beta Protocol", "en", True) in f["titulos"]
    # Y las otras citas, con la suya.
    assert ("Report: of the Commission", "alfa-tratado-1931: pp. 70–71",
            "The commission's view.") in f["citas"]
    assert ("beta-idus-44ac", "alfa", "subject", ca.NOTA_PAPEL) in f["participantes"]
    # El QID del evento es lo que declara la fuente, nunca identidad.
    assert filas(conn, """SELECT scheme, is_primary FROM hist.entity_code
                           WHERE code = 'Q900900101'""") == [("wikidata_fuente", False)]
    assert uno(conn, """SELECT count(*) FROM hist.entity_code WHERE scheme = 'chronoatlas'
                         AND code = 'alfa-tratado-1931' AND NOT is_primary""") == 1


def test_los_vocabularios_son_los_de_la_bd(conn: _Conexion) -> None:
    claves = {k for k, in filas(conn, "SELECT key FROM hist.vocab WHERE kind = 'event_kind'")}
    assert {t for t, _ in ca.TIPOS_EVENTO.values()} <= claves
    assert ca.PAPEL in {k for k, in filas(
        conn, "SELECT key FROM hist.vocab WHERE kind = 'participant_role'")}
    assert set(ca.TIPOS_UNIDAD.values()) <= {k for k, in filas(
        conn, "SELECT key FROM hist.vocab WHERE kind = 'polity_kind'")}


def test_un_tipo_fuera_del_vocabulario_aborta(conn: _Conexion, fijado: Path, tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(TIPOS, "beta-idus-44ac", ("inventado", ""))
    with pytest.raises(ValueError, match="fuera de hist.vocab"):
        _ejecuta(conn, fijado, tmp_path)
    assert uno(conn, """SELECT count(*) FROM staging.hist_cruce
                         WHERE raw_source_id = 'chronoatlas'""") == 0


def test_las_fichas_como_las_espera_el_down_de_la_160(conn: _Conexion, fijado: Path,
                                                      tmp_path: Path) -> None:
    mundo(conn)
    _ejecuta(conn, fijado, tmp_path)
    filas_ = filas(conn, """SELECT source_kind, raw_source_id, note, license, published_year
                              FROM hist.source WHERE note LIKE 'chronoatlas:%'""")
    assert len(filas_) == 2
    for kind, raw, nota, _, _ in filas_:
        assert kind == "bibliography" and nota.startswith("chronoatlas:")
        assert raw in {"frus_office_historian", "appeal_lytton"}
    assert {x[3] for x in filas_} == {"Public domain (a work of an imaginary government).",
                                      ca.SIN_LICENCIA}
    assert {x[4] for x in filas_} == {1948, 1932}


def test_la_interpretacion_por_defecto_no_ve_nada(conn: _Conexion, fijado: Path,
                                                  tmp_path: Path) -> None:
    mundo(conn)
    antes = uno(conn, "SELECT count(*) FROM hist.v_event")
    _ejecuta(conn, fijado, tmp_path)
    assert uno(conn, "SELECT count(*) FROM hist.v_event") == antes
    assert uno(conn, """SELECT count(*) FROM hist.v_event e
                         JOIN hist.entity_code c ON c.entity_id = e.entity_id
                        WHERE c.scheme = 'chronoatlas'""") == 0
    assert uno(conn, """SELECT count(*) FROM hist.v_polity p
                         JOIN hist.entity_code c ON c.entity_id = p.entity_id
                        WHERE c.scheme = 'chronoatlas'""") == 0
    # Nada de las polities de defecto cuelga de esta interpretación: ni nombres, ni códigos...
    assert uno(conn, """SELECT count(*) FROM hist.event_participant ep
                         JOIN hist.v_polity p ON p.entity_id = ep.participant_id
                         JOIN hist.event e ON e.entity_id = ep.event_id
                         JOIN hist.interpretation_assertion ia ON ia.assertion_id = e.assertion_id
                         JOIN hist.interpretation i ON i.id = ia.interpretation_id
                        WHERE i.key = 'chronoatlas'""") == 0
    # ... y lo que sí puede leerse es por interpretación.
    assert uno(conn, """SELECT count(*) FROM hist.v_polity_interp
                         WHERE interpretacion = 'chronoatlas'""") == 2
    # Sin lindes: el mapa de esta interpretación no pinta nada.
    assert uno(conn, """SELECT count(*) FROM hist.shape_de('chronoatlas', '1932-01-01')""") == 0


def test_los_anexos_llevan_su_licencia_en_el_raw_lake(conn: _Conexion, fijado: Path,
                                                      tmp_path: Path) -> None:
    mundo(conn)
    _ejecuta(conn, fijado, tmp_path)
    licencia = {
        url: (lic, atr) for url, lic, atr in filas(
            conn, """SELECT document_url, license_at_retrieval, attribution_text
                       FROM raw.raw_documents WHERE source_id = 'chronoatlas'""")}
    base = ca.URL_CRUDA.format(commit=hf.pin("chronoatlas").ref, ruta="data/")
    assert licencia[f"{base}imports/cshapes-2-0/polity-crosswalk.yaml#csv"][0] == "CC-BY-NC-SA-4.0"
    assert licencia[f"{base}imports/cshapes-2-0/polity-crosswalk.yaml"][0] == "CC-BY-NC-SA-4.0"
    assert licencia[f"{base}imports/cliopatria/polity-crosswalk.yaml#csv"][0] == "CC-BY-4.0"
    assert licencia[f"{base}LICENSE"][0] == "CC0-1.0"
    assert "Schvitz" in licencia[f"{base}imports/cshapes-2-0/LICENSE.md"][1]
    # El extracto, el documento principal, sí es CC0: por eso no lleva ningún cruce.
    principal = next(v for u, v in licencia.items() if "/tree/" in u)
    assert principal[0] == "CC0-1.0"


def test_el_simulacro_no_deja_nada(conn: _Conexion, fijado: Path, tmp_path: Path) -> None:
    mundo(conn)
    antes = foto(conn)
    c = _ejecuta(conn, fijado, tmp_path, dry_run=True)
    assert c["eventos_nuevos"] == 5
    assert foto(conn) == antes
    assert uno(conn, "SELECT count(*) FROM raw.raw_documents WHERE source_id='chronoatlas'") == 0


# ── El contrato de staging.hist_cruce ─────────────────────────────────────────


def test_los_cruces_son_el_contrato(conn: _Conexion, fijado: Path, tmp_path: Path) -> None:
    mundo(conn)
    _ejecuta(conn, fijado, tmp_path)
    por_clave = {(x[1], x[2]): x for x in foto(conn)["cruces"]}
    clio = por_clave[("cliopatria-alfa-sintetica", "wikidata:Q900900001")]
    assert clio[0] == "cliopatria" and clio[3] == "same-state"
    assert clio[8] == "CC-BY-4.0" and clio[9] == "4df9d52/cliopatria-v0.2.0"
    assert por_clave[("cliopatria-beta-sintetica", "ohm_relation:900003")][0] == "cliopatria"
    cs = por_clave[("cshapes-1", "wikidata:Q900900001")]
    assert cs[0] == "cshapes_2_0" and cs[8] == "CC-BY-NC-SA-4.0"
    assert cs[4:7] == ("", "1949-12-08", "Hasta aquí es Alfa.")
    assert por_clave[("cshapes-1", "ohm_relation:900003")][4:6] == ("1949-12-08", "")
    # El enlace de CShapes a una unidad de Cliopatria se guarda igual, con su identificador.
    otra = por_clave[("cshapes-1", "cliopatria-otra")]
    assert otra[3] == "dependency" and otra[8] == "CC-BY-NC-SA-4.0"
    # Y un destino que no se puede resolver, tal cual.
    assert por_clave[("cshapes-1", "ya-no-existe")][2] == "ya-no-existe"


def _cruce(c: _Conexion, origen: str) -> list[tuple]:
    return sorted(filas(c, """SELECT ref_destino, por_que FROM staging.hist_cruce
                               WHERE raw_source_id = 'chronoatlas' AND ref_origen = %s""", origen))


def test_ref_destino_es_uno_que_resuelve_si_lo_hay(conn: _Conexion, fijado: Path,
                                                   tmp_path: Path) -> None:
    """El QID y la relación menor no están en la BD; la otra relación de esa polity, sí."""
    polity_defecto(conn, "Alfa", ("ohm_relation", "900002"))
    polity_defecto(conn, "Beta OHM", ("ohm_relation", "900003"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert _cruce(conn, "cliopatria-alfa-sintetica")[0][0] == "ohm_relation:900002"
    assert c["cruces_destino_alternativo"] == 2
    # Sigue resolviendo a una polity, que es para lo que los otros adaptadores lo leen...
    assert uno(conn, """SELECT count(*) FROM hist.v_entity_code
                         WHERE scheme = 'ohm_relation' AND code = '900002'""") == 1
    # ... y el CSV no depende de la BD: dice lo mismo, y conserva la polity de ChronoAtlas.
    cap = ca.capturar(None, fijado)
    csv_cruces = cap.extra["cruces-cliopatria.csv"].contenido.decode("utf-8")
    assert "wikidata:Q900900001" in csv_cruces and "900002" not in csv_cruces
    assert _sin_cambios(_ejecuta(conn, fijado, tmp_path))


def test_ref_destino_sin_nada_que_resuelva_se_queda_como_estaba(conn: _Conexion, fijado: Path,
                                                                tmp_path: Path) -> None:
    c = _ejecuta(conn, fijado, tmp_path)
    assert _cruce(conn, "cliopatria-alfa-sintetica")[0][0] == "wikidata:Q900900001"
    assert _cruce(conn, "cliopatria-beta-sintetica")[0][0] == "ohm_relation:900003"
    assert c["cruces_destino_alternativo"] == 0


def test_ref_destino_de_una_polity_sin_qid_no_es_la_menor_si_no_esta(conn: _Conexion, fijado: Path,
                                                                     tmp_path: Path) -> None:
    polity_defecto(conn, "Alfa", ("ohm_relation", "900002"))
    lote = _lote(fijado)
    lote.extra["cruces"] = [
        replace(x, ref_destino="ohm_relation:900001",
                candidatos=("ohm_relation:900001", "ohm_relation:900002"))
        if x.ref_origen == "cliopatria-alfa-sintetica" else x for x in lote.extra["cruces"]]
    hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert _cruce(conn, "cliopatria-alfa-sintetica")[0][0] == "ohm_relation:900002"


def test_dos_cruces_que_acaban_en_el_mismo_destino_son_una_fila(conn: _Conexion, fijado: Path,
                                                                tmp_path: Path) -> None:
    """La clave única de la tabla incluye `ref_destino`: sin fundirlos, la carga aborta."""
    polity_defecto(conn, "Alfa", ("ohm_relation", "900002"))
    lote = _lote(fijado)
    base = next(x for x in lote.extra["cruces"] if x.ref_origen == "cliopatria-alfa-sintetica")
    lote.extra["cruces"] = [
        *lote.extra["cruces"],
        replace(base, ref_destino="ohm_relation:900001", por_que="Otro porqué",
                candidatos=("ohm_relation:900001", "ohm_relation:900002"))]
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert _cruce(conn, "cliopatria-alfa-sintetica") == [
        ("ohm_relation:900002", "The same Wikidata ID (Q900900001). · Otro porqué")]
    assert c["cruces_fundidos"] == 1


# ── Identidad ─────────────────────────────────────────────────────────────────


def test_casa_con_su_polity_sin_escribir_sobre_ella(conn: _Conexion, fijado: Path,
                                                    tmp_path: Path) -> None:
    defecto = mundo(conn)
    nombres = uno(conn, "SELECT count(*) FROM hist.v_name")
    codigos = uno(conn, "SELECT count(*) FROM hist.v_entity_code")
    c = _ejecuta(conn, fijado, tmp_path)
    eq = {x[0]: x for x in foto(conn)["equivalencias"]}
    # El QID y sus dos relaciones dan la misma polity: se ha verificado.
    assert eq["alfa"][1:4] == (defecto["alfa"], "misma", "qid_verificado")
    # Sin QID, la evidencia es la relación.
    assert eq["beta"][1:4] == (defecto["beta"], "misma", "cruce_chronoatlas")
    # Sin lindes no hay con qué contrastarla en el mapa: la tubería la rebaja.
    assert eq["alfa"][4] == "possible"
    assert eq["alfa"][5] == "CC0-1.0"
    assert c["unidades_casadas"] == 2 and c["identidad_qid_verificado"] == 1
    assert c["identidad_por_relacion"] == 1
    # Nada nuevo cuelga de las polities de defecto, y las unidades son otra fila.
    assert uno(conn, "SELECT count(*) FROM hist.v_name") == nombres
    assert uno(conn, "SELECT count(*) FROM hist.v_entity_code") == codigos
    assert filas(conn, """SELECT count(*) FROM hist.entity_code
                           WHERE scheme = 'wikidata_fuente' AND code = 'Q900900001'""") == [(1,)]
    assert not filas(conn, """SELECT 1 FROM staging.hist_identidad_propuesta
                               WHERE raw_source_id = 'chronoatlas'""")


def test_un_qid_que_contradice_a_sus_relaciones_va_a_revision(conn: _Conexion, fijado: Path,
                                                              tmp_path: Path) -> None:
    alfa = polity_defecto(conn, "Alfa por relación", ("ohm_relation", "900001"),
                          ("ohm_relation", "900002"))
    polity_defecto(conn, "Otra con el QID", ("wikidata", "Q900900001"))
    polity_defecto(conn, "Beta OHM", ("ohm_relation", "900003"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["propuestas:qid_sospechoso"] == 1 and c["identidad_qid_verificado"] == 0
    prop = filas(conn, """SELECT unidad_ref, tipo, candidatos_clave, licencia_evidencia
                            FROM staging.hist_identidad_propuesta
                           WHERE raw_source_id = 'chronoatlas'""")
    assert prop[0][:2] == ("alfa", "qid_sospechoso") and prop[0][3] == "CC0-1.0"
    # Se queda la relación: es lo que de verdad comparte con OHM.
    eq = {x[0]: x for x in foto(conn)["equivalencias"]}
    assert eq["alfa"][1:4] == (alfa, "misma", "cruce_chronoatlas")


def test_relaciones_repartidas_entre_polities_no_casan(conn: _Conexion, fijado: Path,
                                                       tmp_path: Path) -> None:
    polity_defecto(conn, "Una", ("wikidata", "Q900900001"), ("ohm_relation", "900001"))
    polity_defecto(conn, "Otra", ("ohm_relation", "900002"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["propuestas:casamiento_dudoso"] == 1 and c["identidad_en_duda"] == 1
    assert "alfa" not in {x[0] for x in foto(conn)["equivalencias"]}


def test_sin_destino_en_la_bd_queda_sin_casar(conn: _Conexion, fijado: Path,
                                              tmp_path: Path) -> None:
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["identidad_sin_destino"] == 2 and c["unidades_casadas"] == 0
    assert foto(conn)["equivalencias"] == []


def _equivalencia(c: _Conexion, slug: str) -> tuple[str, str]:
    """(metodo, evidencia) de la equivalencia de una unidad."""
    return filas(c, """
        SELECT q.metodo, q.evidencia FROM hist.equivalencia q
          JOIN hist.entity_code pc ON pc.entity_id = q.polity_id AND pc.is_primary
         WHERE pc.scheme = 'chronoatlas' AND pc.code = %s""", slug)[0]


def test_la_relacion_menor_ausente_casa_por_la_que_esta(conn: _Conexion, fijado: Path,
                                                        tmp_path: Path) -> None:
    """El QID no está y la relación 900001 tampoco: la que casa es 900002, y hay que usarla."""
    alfa = polity_defecto(conn, "Alfa", ("ohm_relation", "900002"))
    beta = polity_defecto(conn, "Beta OHM", ("ohm_relation", "900003"))
    c = _ejecuta(conn, fijado, tmp_path)
    eq = {x[0]: x for x in foto(conn)["equivalencias"]}
    assert eq["alfa"][1:4] == (alfa, "misma", "cruce_chronoatlas")
    assert eq["beta"][1:4] == (beta, "misma", "cruce_chronoatlas")
    assert c["identidad_por_relacion"] == 2 and c["unidades_casadas"] == 2
    assert c["unidades_sin_casar"] == 0
    assert c["identidad_relaciones_ausentes"] == 1 and c["identidad_sin_destino"] == 0
    # Sin abrir una duda: una relación que falta no contradice a la que está.
    assert not filas(conn, """SELECT 1 FROM staging.hist_identidad_propuesta
                               WHERE raw_source_id = 'chronoatlas'""")
    assert "No están en la BD: 900001." in _equivalencia(conn, "alfa")[1]
    assert _sin_cambios(_ejecuta(conn, fijado, tmp_path))


def test_el_contador_no_cuenta_lo_que_no_ha_casado(conn: _Conexion, fijado: Path,
                                                   tmp_path: Path) -> None:
    polity_defecto(conn, "Beta OHM", ("ohm_relation", "900003"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["identidad_por_relacion"] == 1 and c["unidades_casadas"] == 1
    assert c["identidad_sin_destino"] == 1 and c["identidad_relaciones_ausentes"] == 2


def test_un_qid_que_no_esta_en_la_bd_no_se_verifica(conn: _Conexion, fijado: Path,
                                                    tmp_path: Path) -> None:
    alfa = polity_defecto(conn, "Alfa sin QID", ("ohm_relation", "900001"),
                          ("ohm_relation", "900002"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["identidad_qid_verificado"] == 0 and c["identidad_por_relacion"] == 1
    assert {x[0]: x[1:4] for x in foto(conn)["equivalencias"]} == {
        "alfa": (alfa, "misma", "cruce_chronoatlas")}


def test_qid_verificado_exige_todas_las_relaciones(conn: _Conexion, fijado: Path,
                                                   tmp_path: Path) -> None:
    """900001 no resuelve a nada: decir que el QID y TODAS coinciden sería falso."""
    alfa = polity_defecto(conn, "Alfa", ("wikidata", "Q900900001"), ("ohm_relation", "900002"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["identidad_qid_verificado"] == 0 and c["identidad_por_relacion"] == 1
    assert {x[0]: x[1:4] for x in foto(conn)["equivalencias"]} == {
        "alfa": (alfa, "misma", "cruce_chronoatlas")}
    metodo, evidencia = _equivalencia(conn, "alfa")
    assert metodo == "cruce_chronoatlas" and "No están en la BD: 900001." in evidencia


def test_qid_verificado_dice_lo_que_es(conn: _Conexion, fijado: Path, tmp_path: Path) -> None:
    mundo(conn)
    _ejecuta(conn, fijado, tmp_path)
    metodo, evidencia = _equivalencia(conn, "alfa")
    assert metodo == "qid_verificado"
    assert "900001, 900002" in evidencia and "no una verificación externa" in evidencia


def test_con_las_relaciones_ausentes_queda_el_qid_y_lo_dice(conn: _Conexion, fijado: Path,
                                                            tmp_path: Path) -> None:
    polity_defecto(conn, "Alfa solo QID", ("wikidata", "Q900900001"))
    c = _ejecuta(conn, fijado, tmp_path)
    # Las dos de alfa y la de beta.
    assert c["identidad_solo_qid"] == 1 and c["identidad_relaciones_ausentes"] == 3
    assert "900001, 900002" in _equivalencia(conn, "alfa")[1]


def test_solo_el_qid_casa_sin_llamarse_verificado(conn: _Conexion, fijado: Path,
                                                  tmp_path: Path) -> None:
    polity_defecto(conn, "Alfa solo QID", ("wikidata", "Q900900001"))
    c = _ejecuta(conn, fijado, tmp_path)
    assert c["identidad_solo_qid"] == 1 and c["identidad_qid_verificado"] == 0
    assert {x[0]: x[3] for x in foto(conn)["equivalencias"]} == {"alfa": "cruce_chronoatlas"}


# ── Recarga ───────────────────────────────────────────────────────────────────


def test_el_segundo_run_no_cambia_nada(conn: _Conexion, fijado: Path, tmp_path: Path) -> None:
    mundo(conn)
    _ejecuta(conn, fijado, tmp_path)
    antes = foto(conn)
    c = _ejecuta(conn, fijado, tmp_path)
    assert hf.cambios(c) == {}
    assert ca.cambios_extra(c) == {}
    assert foto(conn) == antes


def _ajeno(c: _Conexion) -> dict[str, Any]:
    """Filas de otros con forma parecida: una ficha, una afirmación, un evento y un cruce."""
    with c.cursor() as cur:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
        src = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.source (entity_id, source_kind, title, license, note,
                                                raw_source_id)
                       VALUES (%s, 'bibliography', 'Ajena', 'CC0-1.0', 'otra:ficha',
                               'wikidata')""", (src,))
        cur.execute("""INSERT INTO hist.assertion (source_id, locator, note)
                       VALUES (%s, 'alfa-tratado-1931: document 1, p. 1', 'ajena') RETURNING id""",
                    (src,))
        asrt = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (asrt,))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('event') RETURNING id")
        ev = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.event (entity_id, event_kind, note, assertion_id)
                       VALUES (%s, 'treaty', 'Nota ajena', %s)""", (ev, asrt))
        # Con un código `chronoatlas` no primario, como los propios, y de otra interpretación: uno
        # que el lote no trae (no se puede borrar) y otro que sí (no se puede pisar).
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                              assertion_id)
                       VALUES (%s, 'chronoatlas', 'evento-ajeno', false, %s)""", (ev, asrt))
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('event') RETURNING id")
        tocayo = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.event (entity_id, event_kind, note, assertion_id)
                       VALUES (%s, 'war', 'Nota ajena', %s)""", (tocayo, asrt))
        cur.execute("""INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary,
                              assertion_id)
                       VALUES (%s, 'chronoatlas', 'alfa-tratado-1931', false, %s)""",
                    (tocayo, asrt))
        cur.execute("""INSERT INTO staging.hist_cruce (raw_source_id, version, fichero, dataset,
                              ref_origen, ref_destino, tipo, licencia)
                       VALUES ('cliopatria', 'v', 'f', 'cliopatria', 'a', 'b', 'c', 'CC-BY-4.0')""")
    return {"src": src, "asrt": asrt, "ev": ev, "tocayo": tocayo}


def _sigue_lo_ajeno(c: _Conexion, a: dict[str, Any]) -> None:
    assert uno(c, "SELECT count(*) FROM hist.source WHERE entity_id = %s", a["src"]) == 1
    assert uno(c, "SELECT count(*) FROM hist.assertion WHERE id = %s", a["asrt"]) == 1
    assert uno(c, "SELECT count(*) FROM hist.event WHERE entity_id = %s", a["ev"]) == 1
    assert filas(c, """SELECT event_kind, note FROM hist.event WHERE entity_id = %s""",
                 a["tocayo"]) == [("war", "Nota ajena")]
    assert uno(c, """SELECT count(*) FROM hist.entity_code WHERE entity_id = ANY(%s)
                      AND scheme = 'chronoatlas'""", [a["ev"], a["tocayo"]]) == 2
    assert uno(c, "SELECT count(*) FROM staging.hist_cruce WHERE raw_source_id='cliopatria'") == 1


def _lote(tar: Path) -> hf.Lote:
    return ca.normaliza(ca.capturar(None, tar))


def test_lo_que_desaparece_se_va_y_lo_ajeno_se_queda(conn: _Conexion, fijado: Path,
                                                     tmp_path: Path) -> None:
    mundo(conn)
    ajeno = _ajeno(conn)
    c = hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    assert c["eventos_nuevos"] == 5
    eventos_antes = uno(conn, "SELECT count(*) FROM hist.event")
    nodos_antes = uno(conn, "SELECT count(*) FROM public.entities")
    # Se van tres eventos (y sus citas), un cruce y una ficha que ya nadie cita.
    lote = _lote(fijado)
    lote.extra["eventos"] = [e for e in lote.extra["eventos"]
                             if e.id in ("kappa-intervalo", "iota-participante-raro")]
    lote.extra["fichas"] = [f for f in lote.extra["fichas"] if f.id == "doc-dos"]
    lote.extra["cruces"] = lote.extra["cruces"][1:]
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert c["eventos_borrados"] == 3
    assert c["fichas_borradas"] == 1
    assert c["cruces_borrados"] == 1
    assert c["citas_borradas"] == 4
    assert uno(conn, "SELECT count(*) FROM hist.event") == eventos_antes - 3
    # Eventos y ficha, también sus nodos.
    assert uno(conn, "SELECT count(*) FROM public.entities") == nodos_antes - 4
    f = foto(conn)
    assert {x[0] for x in f["eventos"]} == {"kappa-intervalo", "iota-participante-raro"}
    assert {x[0] for x in f["citas"]} == {"Report: of the Commission"}
    # Títulos y códigos caen con su evento.
    assert uno(conn, """SELECT count(*) FROM hist.entity_code
                         WHERE scheme = 'wikidata_fuente' AND code = 'Q900900101'""") == 0
    assert ("Alfa–Beta Protocol", "en", True) not in f["titulos"]
    _sigue_lo_ajeno(conn, ajeno)
    # Y lo mismo otra vez ya no cambia nada.
    lote2 = _lote(fijado)
    lote2.extra.update({"eventos": lote.extra["eventos"], "fichas": lote.extra["fichas"],
                        "cruces": lote.extra["cruces"]})
    c = hf.carga(conn, ca.FUENTE, lote2, extra=ca.carga_extra)
    assert _sin_cambios(c)


def test_un_cambio_de_cita_primera_mueve_la_afirmacion(conn: _Conexion, fijado: Path,
                                                       tmp_path: Path) -> None:
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    lote = _lote(fijado)
    lote.extra["eventos"] = [
        replace(e, citas=tuple(reversed(e.citas)), titulo="Otro título", nota="Otra nota")
        if e.id == "alfa-tratado-1931" else e for e in lote.extra["eventos"]]
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert c["eventos_cambiados"] == 1 and c["citas_nuevas"] == 0 and c["citas_borradas"] == 0
    fila = next(x for x in foto(conn)["eventos"] if x[0] == "alfa-tratado-1931")
    assert fila[8] == "alfa-tratado-1931: pp. 70–71" and fila[7] == "Otra nota"
    assert fila[9] == "Report: of the Commission"
    assert ("Otro título", "en", True) in foto(conn)["titulos"]
    # El título y los códigos siguen a la afirmación nueva: si no, borrarla daría error de FK.
    assert uno(conn, """SELECT count(DISTINCT x.assertion_id) FROM
                        (SELECT n.assertion_id FROM hist.entity_name n
                          WHERE n.name = 'Otro título'
                         UNION ALL
                         SELECT c.assertion_id FROM hist.entity_code c
                          WHERE c.code = 'alfa-tratado-1931') x""") == 1


def test_un_participante_que_se_va_sale_del_evento(conn: _Conexion, fijado: Path,
                                                   tmp_path: Path) -> None:
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    lote = _lote(fijado)
    lote.extra["eventos"] = [
        replace(e, participantes=("alfa",)) if e.id == "alfa-tratado-1931" else e
        for e in lote.extra["eventos"]]
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert c["participantes_borrados"] == 1
    fila = ("alfa-tratado-1931", "beta", "subject", ca.NOTA_PAPEL)
    assert fila not in foto(conn)["participantes"]


def test_una_cita_nueva_y_un_cruce_cambiado_cuentan(conn: _Conexion, fijado: Path,
                                                    tmp_path: Path) -> None:
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    lote = _lote(fijado)
    lote.extra["cruces"] = [replace(x, por_que="Otro porqué") if i == 0 else x
                            for i, x in enumerate(lote.extra["cruces"])]
    lote.extra["fichas"] = [replace(f, titulo="Título nuevo") if f.id == "doc-dos" else f
                            for f in lote.extra["fichas"]]
    lote.extra["eventos"] = [
        replace(e, citas=(*e.citas, ca.Cita("doc-dos", "p. 99", "nueva")))
        if e.id == "beta-idus-44ac" else e for e in lote.extra["eventos"]]
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert ca.cambios_extra(c) == {"fichas_cambiadas": 1, "citas_nuevas": 1, "cruces_cambiados": 1}


def test_lote_vacio_y_permitir_borrado(conn: _Conexion, fijado: Path, tmp_path: Path) -> None:
    mundo(conn)
    ajeno = _ajeno(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    with pytest.raises(hf.FrenoDeSeguridad, match="lote viene vacío"):
        hf.carga(conn, ca.FUENTE, hf.Lote(), extra=ca.carga_extra)
    # El freno no ha tocado nada; con --permitir-borrado se va todo lo suyo, y nada más.
    assert len(foto(conn)["eventos"]) == 5
    c = hf.carga(conn, ca.FUENTE, hf.Lote(), extra=ca.carga_extra, permitir_borrado=True)
    assert c["eventos_borrados"] == 5 and c["fichas_borradas"] == 2 and c["cruces_borrados"] == 6
    assert c["unidades_borradas"] == 2 and c["citas_borradas"] >= 5
    f = foto(conn)
    assert not f["eventos"] and not f["fichas"] and not f["cruces"] and not f["equivalencias"]
    _sigue_lo_ajeno(conn, ajeno)


def test_el_freno_salta_si_se_van_todas_las_unidades(conn: _Conexion, fijado: Path,
                                                     tmp_path: Path) -> None:
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    lote = _lote(fijado)
    lote.unidades = []
    lote.identidad = []
    with pytest.raises(hf.FrenoDeSeguridad, match="unidades"):
        hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)


def test_una_ficha_citada_por_otra_interpretacion_se_queda(conn: _Conexion, fijado: Path,
                                                           tmp_path: Path) -> None:
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    src = uno(conn, "SELECT entity_id FROM hist.source WHERE note LIKE 'chronoatlas:doc-dos %'")
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO hist.assertion (source_id, locator)
                       VALUES (%s, 'la cita ajena') RETURNING id""", (src,))
        ajena = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE is_default""", (ajena,))
    lote = _lote(fijado)
    lote.extra["fichas"] = [f for f in lote.extra["fichas"] if f.id != "doc-dos"]
    lote.extra["eventos"] = [replace(e, citas=tuple(x for x in e.citas if x.ficha != "doc-dos"))
                             for e in lote.extra["eventos"] if e.id in ("beta-idus-44ac",)]
    lote.extra["eventos"].append(next(
        replace(e, citas=(ca.Cita("libro-uno", "p. 1"),)) for e in _lote(fijado).extra["eventos"]
        if e.id == "iota-participante-raro"))
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert c["fichas_borradas"] == 0
    assert uno(conn, "SELECT count(*) FROM hist.source WHERE entity_id = %s", src) == 1
    # Y su cita sigue ahí, en su interpretación: las de `chronoatlas` se han ido, esta no.
    assert uno(conn, """SELECT count(*) FROM hist.interpretation_assertion ia
                          JOIN hist.interpretation i ON i.id = ia.interpretation_id
                         WHERE ia.assertion_id = %s AND i.is_default""", ajena) == 1
    assert c["citas_borradas"] >= 1


def test_una_cita_de_otra_ficha_en_esta_interpretacion_se_queda(conn: _Conexion, fijado: Path,
                                                                tmp_path: Path) -> None:
    """La limpieza mira ficha E interpretación: solo la interpretación no basta."""
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO public.entities (entity_type) VALUES ('source') RETURNING id")
        src = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.source (entity_id, source_kind, title, license, note,
                                                raw_source_id)
                       VALUES (%s, 'bibliography', 'Ajena', 'CC0-1.0', 'otra:ficha',
                               'wikidata')""", (src,))
        cur.execute("""INSERT INTO hist.assertion (source_id, locator)
                       VALUES (%s, 'otra cita') RETURNING id""", (src,))
        ajena = cur.fetchone()[0]
        cur.execute("""INSERT INTO hist.interpretation_assertion (interpretation_id, assertion_id)
                       SELECT id, %s FROM hist.interpretation WHERE key = 'chronoatlas'""",
                    (ajena,))
    c = hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    assert ca.cambios_extra(c) == {}
    assert uno(conn, "SELECT count(*) FROM hist.assertion WHERE id = %s", ajena) == 1


def test_cambiar_la_nota_de_una_cita_cuenta_como_cambio(conn: _Conexion, fijado: Path,
                                                        tmp_path: Path) -> None:
    mundo(conn)
    hf.carga(conn, ca.FUENTE, _lote(fijado), extra=ca.carga_extra)
    lote = _lote(fijado)
    lote.extra["eventos"] = [
        replace(e, citas=tuple(replace(x, nota="Nota nueva") if x.ficha == "doc-dos" else x
                               for x in e.citas))
        if e.id == "alfa-tratado-1931" else e for e in lote.extra["eventos"]]
    c = hf.carga(conn, ca.FUENTE, lote, extra=ca.carga_extra)
    assert ca.cambios_extra(c) == {"citas_cambiadas": 1}
    assert ("Report: of the Commission", "alfa-tratado-1931: pp. 70–71",
            "Nota nueva") in foto(conn)["citas"]


def test_un_papel_fuera_del_vocabulario_aborta(conn: _Conexion, fijado: Path, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ca, "PAPEL", "inventado")
    with pytest.raises(ValueError, match="participant_role fuera de hist.vocab"):
        _ejecuta(conn, fijado, tmp_path)
