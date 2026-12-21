"""Integracion de las lindes editoriales con `hist-ohm-sync` (154), contra una BD de usar y tirar.

Se salta sin `DATAMAPS_TEST_DB` (la CI no tiene BD) y SE NIEGA a correr si el nombre de la
BD no empieza por `t_`: vacia `hist.*` antes de empezar. Pensado para una copia de la
plantilla con las migraciones aplicadas (`migrate up`).

El caso, con tres polities de juguete en el Atlantico Sur:
  Alfa  (Q900001): 1800-1850 cargada; 1850-1900 con el contorno abierto (0,05°): rechazada.
  Beta  (Q900002): 1800-1900, al lado de Alfa.
  Gamma (Q900003): solo un nodo `label`, sin ways.
Lo que se comprueba es el «hecho cuando» de la tarea: la correccion editorial de Alfa
1850-1900 entra, el sync siguiente no la pisa ni cambia nada (idempotencia), cuando OHM
arregla la relacion el mapa sigue sin pintar dos veces y el sync lo avisa, y al pasarla a
`en_ohm` la editorial se retira y se ve la de OHM.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from datamaps_ingest import hist_lindes as hl
from datamaps_ingest import hist_ohm, ohm
from datamaps_ingest.hist_lindes import COLUMNAS
from datamaps_ingest.sources.ohm_fronteras import Instantanea

DSN = os.environ.get("DATAMAPS_TEST_DB")
pytestmark = pytest.mark.skipif(not DSN, reason="sin DATAMAPS_TEST_DB (integracion con BD)")

VACIAR = ("hist.linde_editorial, hist.territory_shape, hist.ohm_relacion_informe, hist.tie, "
          "hist.entity_code, hist.entity_name, hist.relation, hist.succession, hist.tenure, "
          "hist.event_participant, hist.event, hist.person, hist.polity, hist.territory, "
          "hist.source, hist.assertion")


def _rel(rid: int, qid: str, nombre: str, ini: str, fin: str | None, ways: list[int]) -> dict:
    tags = {"boundary": "administrative", "admin_level": "2", "type": "boundary",
            "name": nombre, "wikidata": qid, "start_date": ini}
    if fin:
        tags["end_date"] = fin
    miembros = ([{"type": "way", "ref": w, "role": "outer"} for w in ways]
                or [{"type": "node", "ref": 1, "role": "label"}])
    return {"id": rid, "type": "relation", "tags": tags, "members": miembros}


def instantanea(arreglada: bool = False) -> Instantanea:
    ways = {
        11: [(-20.0, -40.0), (-18.0, -40.0), (-18.0, -38.0), (-20.0, -38.0), (-20.0, -40.0)],
        12: [(-20.0, -40.0), (-18.0, -40.0), (-18.0, -38.0)],
        # El hueco de 0,05° entre (-18, -38) y (-18, -37.95): OHM lo «arregla» con la 14.
        13: [(-18.0, -37.95), (-20.0, -38.0), (-20.0, -40.0)],
        14: [(-18.0, -38.0), (-18.0, -37.95)],
        21: [(-18.0, -40.0), (-16.0, -40.0), (-16.0, -38.0), (-18.0, -38.0), (-18.0, -40.0)],
    }
    rels = [
        _rel(101, "Q900001", "Alfa", "1800", "1849", [11]),
        _rel(102, "Q900001", "Alfa", "1850", "1899", [12, 13, 14] if arreglada else [12, 13]),
        _rel(201, "Q900002", "Beta", "1800", "1899", [21]),
        _rel(301, "Q900003", "Gamma", "1800", "1899", []),
    ]
    return Instantanea({"formato": "ohm_fronteras/1", "timestamp_osm_base": "2026-10-11"},
                       rels, [], [], ways)


def catalogo(tmp_path: Path, **cambios) -> Path:
    ins = instantanea()
    x = ohm.ensambla(next(r for r in ins.relaciones if r["id"] == 102), ins.ways,
                     tolerancia_puente=0.08)
    assert x.ok
    from shapely import wkb
    from shapely.geometry import mapping

    d = tmp_path / "hist_lindes"
    d.mkdir(exist_ok=True)
    (d / "alfa.geojson").write_text(json.dumps(mapping(wkb.loads(bytes.fromhex(x.geom_hex)))))
    f = {"clave": "alfa_1850", "polity_ref": "wikidata:Q900001", "start_earliest": "1850-01-01",
         "start_latest": "1850-12-31", "end_earliest": "1899-01-01", "end_latest": "1900-01-01",
         "precision": "year", "geojson": "alfa.geojson", "metodo": "cosido",
         "fuente": "OHM r102 cosida a 0,08", "licencia_fuente": "CC0-1.0",
         "confianza": "probable", "sustituye": "102", "ohm_estado": "pendiente",
         "ohm_changeset": "", "ohm_relacion": "", "ohm_fecha": "", "ohm_motivo": "",
         "nota": "Cierra el contorno de Alfa 1850-1900."}
    f.update(cambios)
    ruta = tmp_path / "lindes.csv"
    ruta.write_text(",".join(COLUMNAS) + "\n" + ",".join(f'"{f[c]}"' for c in COLUMNAS) + "\n",
                    encoding="utf-8")
    return ruta


@pytest.fixture()
def conn():
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(DSN) as c:
        with c.cursor() as cur:
            cur.execute("SELECT current_database()")
            nombre = cur.fetchone()[0]
            if not nombre.startswith("t_"):
                pytest.fail(f"BD {nombre!r}: esta prueba vacia hist.* y solo corre en una t_*")
            cur.execute(f"TRUNCATE {VACIAR} CASCADE")
            cur.execute("DELETE FROM geo.entidad WHERE origen_modelo = 'hist.polity'")
        c.commit()
        yield c


def _sync(conn, arreglada: bool = False) -> hist_ohm.Informe:
    return hist_ohm.sincroniza(conn, instantanea(arreglada), wikidata=False,
                               progreso=lambda _m: None)


def _carga(conn, ruta: Path):
    return hl.carga(conn, ruta, progreso=lambda _m: None)


def foto(conn) -> dict:
    """Todo lo que el sync o la carga podrian cambiar, resumido en huellas."""
    consultas = {
        "lindes": """SELECT id, territory_id, src_ref, md5(ST_AsBinary(geom_core)), possible,
                            certain, precision, assertion_id FROM hist.territory_shape""",
        "polities": "SELECT entity_id, possible, polity_kind FROM hist.polity",
        "codigos": "SELECT entity_id, scheme, code, is_primary FROM hist.entity_code",
        "nombres": "SELECT entity_id, name, lang, is_primary FROM hist.entity_name",
        "registro": """SELECT clave, shape_id, ohm_estado, nota, sustituye, actualizado_en
                         FROM hist.linde_editorial""",
        "espejo": """SELECT origen_id, entidad_id, vigencia, md5(ST_AsBinary(geom))
                       FROM geo.entidad_frontera WHERE origen_modelo = 'hist.territory_shape'""",
        "cambios": "SELECT count(*) FROM geo.entidad_cambio",
        "afirmaciones": "SELECT id, locator, confidence, evidence_kind, note FROM hist.assertion "
                        "WHERE source_id IS NULL",
    }
    out = {}
    with conn.cursor() as cur:
        for k, q in consultas.items():
            cur.execute(q)
            filas = sorted(repr(f) for f in cur.fetchall())
            out[k] = (len(filas), hashlib.md5("\n".join(filas).encode()).hexdigest())
    return out


def _vista(conn, fecha: str) -> list[str]:
    """src_ref de lo que pinta el mapa de Alfa ese dia (hist.lindes_en)."""
    with conn.cursor() as cur:
        cur.execute("""SELECT s.src_ref FROM hist.lindes_en(%s::date) l
                         JOIN hist.territory_shape s ON s.id = l.shape_id
                         JOIN hist.entity_code c ON c.entity_id = l.polity_id
                        WHERE c.scheme = 'wikidata' AND c.code = 'Q900001'""", (fecha,))
        return sorted(r[0] for r in cur.fetchall())


SIN_CAMBIOS_SYNC = ("lindes_nuevas", "lindes_actualizadas", "lindes_borradas_por_rechazo",
                    "polities_nuevas", "polities_vigencia_cambiada", "territorios_nuevos",
                    "fusiones", "codigos_nuevos", "nombres_nuevos", "nombres_actualizados",
                    "nombres_borrados", "geo_entidades_nuevas", "geo_entidades_borradas",
                    "geo_fronteras_escritas", "geo_fronteras_borradas")


def test_convivencia_idempotencia_y_retirada(conn, tmp_path):
    inf = _sync(conn)
    assert inf.c["relaciones_rechazadas"] == 2  # Alfa 1850 (abierta) y Gamma (sin ways)
    with conn.cursor() as cur:
        cur.execute("""SELECT relation_id, extension IS NOT NULL,
                              ST_NumGeometries(extremos_abiertos),
                              start_earliest::text, end_latest::text
                         FROM hist.ohm_relacion_informe WHERE estado <> 'cargada'
                        ORDER BY relation_id""")
        assert cur.fetchall() == [(102, True, 2, "1850-01-01", "1900-01-01"),
                                  (301, False, None, "1800-01-01", "1900-01-01")]
        cur.execute("SELECT tipo, relation_id FROM hist.huecos_ohm() WHERE tipo = 'rechazo' "
                    "ORDER BY relation_id")
        assert cur.fetchall() == [("rechazo", 102), ("rechazo", 301)]
    assert _vista(conn, "1875-07-01") == []

    # 1. La correccion editorial entra y el mapa la pinta.
    c, est = _carga(conn, catalogo(tmp_path))
    assert c["lindes_nuevas"] == 1 and c["registro_cambiado"] == 1
    assert c["geo_fronteras_escritas"] == 1
    assert not est.redundantes
    assert _vista(conn, "1875-07-01") == ["editorial:alfa_1850"]
    assert _vista(conn, "1825-07-01") == ["ohm_relation:101"]
    with conn.cursor() as cur:
        cur.execute("SELECT relation_id FROM hist.huecos_ohm() WHERE tipo = 'rechazo'")
        assert cur.fetchall() == [(301,)]  # el de Alfa ya esta cubierto
    antes = foto(conn)

    # 2. El sync siguiente no la pisa y no cambia NADA.
    inf = _sync(conn)
    assert {k: inf.c[k] for k in SIN_CAMBIOS_SYNC if inf.c[k]} == {}
    assert inf.c["editoriales_redundantes"] == 0
    assert foto(conn) == antes

    # 3. Ni la carga repetida.
    c, _ = _carga(conn, catalogo(tmp_path))
    assert c["lindes_nuevas"] == c["lindes_actualizadas"] == c["registro_cambiado"] == 0
    assert not any(k.startswith("geo_") for k in c)
    assert foto(conn) == antes

    # 4. Una editorial que taparia solo parte de una linde de OHM se rechaza.
    with pytest.raises(ValueError, match="tapa solo en parte"):
        _carga(conn, catalogo(tmp_path, start_earliest="1840-01-01", start_latest="1840-01-01"))
    conn.rollback()
    assert foto(conn) == antes

    # 5. OHM arregla la relacion: entra su linde, el mapa sigue con la editorial (una sola
    #    linde, sin parpadeo) y el sync avisa de que la editorial sobra.
    inf = _sync(conn, arreglada=True)
    assert inf.c["lindes_nuevas"] == 1
    assert inf.c["editoriales_redundantes"] == 1
    assert any("alfa_1850 redundante" in a and "ohm_relation:102" in a for a in inf.avisos)
    assert _vista(conn, "1875-07-01") == ["editorial:alfa_1850"]
    with conn.cursor() as cur:
        cur.execute(hist_ohm.METRICAS["lindes_tapadas_por_editorial"])
        assert cur.fetchone()[0] == 1
    tras_arreglo = foto(conn)
    inf = _sync(conn, arreglada=True)
    assert {k: inf.c[k] for k in SIN_CAMBIOS_SYNC if inf.c[k]} == {}
    assert foto(conn) == tras_arreglo

    # 6. El editor la pasa a en_ohm: la editorial se borra, el registro se queda y se ve OHM.
    c, est = _carga(conn, catalogo(tmp_path, ohm_estado="en_ohm", ohm_relacion="102",
                                   geojson=""))
    assert c["lindes_retiradas"] == 1 and not est.redundantes
    assert _vista(conn, "1875-07-01") == ["ohm_relation:102"]
    with conn.cursor() as cur:
        cur.execute("SELECT shape_id, ohm_estado, ohm_relacion FROM hist.linde_editorial")
        assert cur.fetchall() == [(None, "en_ohm", 102)]
        cur.execute("SELECT count(*) FROM hist.territory_shape WHERE src_ref LIKE 'editorial:%'")
        assert cur.fetchone()[0] == 0
    final = foto(conn)
    c, _ = _carga(conn, catalogo(tmp_path, ohm_estado="en_ohm", ohm_relacion="102", geojson=""))
    assert c["registro_cambiado"] == 0 and foto(conn) == final
