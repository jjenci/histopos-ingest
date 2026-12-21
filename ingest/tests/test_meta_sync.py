"""Sincronización del metamodelo con el esquema real.

Lo que se prueba aquí es sobre todo lo que `meta-sync` NO debe hacer: pisar la
curación humana y borrar definiciones. Las dos cosas son silenciosas — nadie se
entera hasta que la pantalla se ha vuelto inservible — y por eso tienen test.
"""

from __future__ import annotations

import pytest

from datamaps_ingest import meta_sync
from datamaps_ingest.meta_sync import tipo_de


class FakeCursor:
    def __init__(self, conn: FakeConn) -> None:
        self._c = conn

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self._c.sql.append((sql, params))
        if "FROM meta.objeto" in sql and "clase = 'mapeado'" in sql:
            self._rows = self._c.objetos
        elif "information_schema.columns" in sql:
            self._rows = self._c.columnas
        elif "pg_constraint" in sql:
            self._rows = [(n,) for n in self._c.unicas]
        elif "FROM meta.campo" in sql:
            self._rows = self._c.campos
        else:
            self._rows = []

    def fetchall(self) -> list[tuple]:
        return self._rows


class FakeConn:
    def __init__(self, objetos, columnas, campos, unicas=()) -> None:
        self.objetos = objetos
        self.columnas = columnas
        self.campos = campos
        self.unicas = unicas
        self.sql: list[tuple[str, tuple]] = []

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def escrituras(self) -> str:
        return " ".join(s for s, _ in self.sql if "UPDATE" in s or "INSERT" in s)


OBJETO = [(1, "municipio", "geo", "municipio")]


# ── Traducción de tipos ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "data_type,udt,esperado",
    [
        ("text", "text", "texto"),
        ("character varying", "varchar", "texto"),
        ("integer", "int4", "entero"),
        ("bigint", "int8", "entero"),
        ("double precision", "float8", "numero"),
        ("numeric", "numeric", "numero"),
        ("boolean", "bool", "booleano"),
        ("date", "date", "fecha"),
        ("timestamp with time zone", "timestamptz", "fecha_hora"),
        ("uuid", "uuid", "uuid"),
        ("jsonb", "jsonb", "json"),
        ("ARRAY", "_text", "json"),
    ],
)
def test_tipos_conocidos(data_type: str, udt: str, esperado: str) -> None:
    assert tipo_de(data_type, udt) == esperado


def test_la_geometria_se_reconoce_por_el_udt() -> None:
    """PostGIS llega como USER-DEFINED; sin este caso, un MultiPolygon acabaría
    pintado en un input de texto."""
    assert tipo_de("USER-DEFINED", "geometry") == "geometria"


def test_un_tipo_desconocido_no_revienta() -> None:
    assert tipo_de("tsvector", "tsvector") == "texto"


# ── Altas, actualizaciones y bajas ────────────────────────────────────────────


def _columnas(*nombres_tipos):
    return [(n, t, u, "YES", i + 1) for i, (n, t, u) in enumerate(nombres_tipos)]


def test_da_de_alta_las_columnas_que_faltan() -> None:
    conn = FakeConn(
        OBJETO,
        _columnas(("nombre", "text", "text"), ("poblacion", "integer", "int4")),
        campos=[],
    )
    cambios = meta_sync.sincronizar(conn)
    assert [c.accion for c in cambios] == ["alta", "alta"]
    assert "INSERT INTO meta.campo" in conn.escrituras()


def test_no_pisa_la_curacion_humana() -> None:
    """Al corregir un tipo NO se tocan label, ayuda, orden ni en_listado: son
    decisiones de presentación, y reescribirlas desharía el trabajo de quien
    afinó la pantalla en cada ejecución."""
    conn = FakeConn(
        OBJETO,
        _columnas(("poblacion", "bigint", "int8")),
        campos=[("poblacion", "poblacion", "texto", True)],  # tipo desactualizado
    )
    cambios = meta_sync.sincronizar(conn)
    assert cambios[0].accion == "actualiza"

    update = next(s for s, _ in conn.sql if s.strip().startswith("UPDATE meta.campo"))
    assert "tipo" in update and "requerido" in update
    for curado in ("label", "ayuda", "orden", "en_listado"):
        assert curado not in update, f"meta-sync no debe reescribir {curado}"


def test_desactiva_pero_nunca_borra() -> None:
    conn = FakeConn(
        OBJETO,
        _columnas(("nombre", "text", "text")),
        campos=[("nombre", "nombre", "texto", True), ("viejo", "viejo", "texto", True)],
    )
    cambios = meta_sync.sincronizar(conn)
    assert [(c.campo, c.accion) for c in cambios] == [("viejo", "desactiva")]
    escrituras = conn.escrituras()
    assert "activo = false" in escrituras
    assert "DELETE" not in escrituras


def test_los_campos_nativos_no_se_desactivan() -> None:
    """Un campo sin `columna_fisica` es de un objeto nativo o inventado a mano:
    no tiene columna que pueda desaparecer, así que no se toca."""
    conn = FakeConn(
        OBJETO,
        _columnas(("nombre", "text", "text")),
        campos=[("nombre", "nombre", "texto", True), ("calculado", None, "texto", True)],
    )
    assert meta_sync.sincronizar(conn) == []


def test_reactiva_una_columna_que_vuelve() -> None:
    conn = FakeConn(
        OBJETO,
        _columnas(("nombre", "text", "text")),
        campos=[("nombre", "nombre", "texto", False)],  # estaba desactivado
    )
    cambios = meta_sync.sincronizar(conn)
    assert cambios[0].accion == "actualiza"
    assert "activo = true" in conn.escrituras()


def test_ignora_la_fontaneria_del_esquema() -> None:
    conn = FakeConn(
        OBJETO,
        _columnas(
            ("nombre", "text", "text"),
            ("creado_en", "timestamp with time zone", "timestamptz"),
            ("actualizado_en", "timestamp with time zone", "timestamptz"),
        ),
        campos=[],
    )
    cambios = meta_sync.sincronizar(conn)
    assert [c.campo for c in cambios] == ["nombre"]


def test_dry_run_informa_sin_escribir() -> None:
    conn = FakeConn(OBJETO, _columnas(("nombre", "text", "text")), campos=[])
    cambios = meta_sync.sincronizar(conn, dry_run=True)
    assert len(cambios) == 1
    assert conn.escrituras() == "", "dry-run no debe escribir nada"


def test_tabla_que_ya_no_existe_se_reporta() -> None:
    conn = FakeConn(OBJETO, columnas=[], campos=[])
    cambios = meta_sync.sincronizar(conn)
    assert cambios[0].accion == "desactiva"
    assert "no existe" in cambios[0].detalle


def test_objeto_inexistente_falla_claro() -> None:
    conn = FakeConn([], [], [])
    with pytest.raises(RuntimeError, match="no existe o no es mapeado"):
        meta_sync.sincronizar(conn, solo_objeto="inventado")
