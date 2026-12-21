"""Cada elección se carga con la fuente de la que salió.

`elections.eleccion.source_id` (migración 042) es el único enlace entre los datos
electorales y `raw.raw_sources`, y por tanto de dónde saca la interfaz la licencia
y la atribución de los votos. Si el cargador dejara de escribirlo, la elección se
cargaría igual y el fallo solo se vería en pantalla como "fuente no registrada".
"""

from __future__ import annotations

from datamaps_ingest import load
from datamaps_ingest.sources import mir


class _Cursor:
    def __init__(self, ejecutado: list[tuple[str, tuple]]) -> None:
        self._ejecutado = ejecutado

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple = ()) -> None:
        self._ejecutado.append((sql, params))


class _Conn:
    def __init__(self) -> None:
        self.ejecutado: list[tuple[str, tuple]] = []

    def cursor(self) -> _Cursor:
        return _Cursor(self.ejecutado)


def _cargar(**kwargs: str) -> tuple[str, tuple]:
    conn = _Conn()
    load.upsert_eleccion(
        conn, "generales-2023-07-23", "generales", "2023-07-23",
        "Generales 23J 2023", jurisdiccion_id="ES-CD", **kwargs,
    )
    assert len(conn.ejecutado) == 1
    return conn.ejecutado[0]


def test_eleccion_lleva_la_fuente_del_ministerio_por_defecto() -> None:
    sql, params = _cargar()
    assert "source_id" in sql
    assert params[-1] == mir.SOURCE_ID == "mir_infoelectoral_resultados"


def test_la_fuente_se_puede_sobrescribir() -> None:
    _, params = _cargar(source_id="otra_fuente")
    assert params[-1] == "otra_fuente"


def test_recargar_una_eleccion_actualiza_su_fuente() -> None:
    """El ON CONFLICT debe refrescar `source_id`: si no, una elección recargada
    desde otro proveedor se quedaría atribuida al anterior."""
    sql, _ = _cargar()
    assert "ON CONFLICT" in sql
    conflicto = sql.split("ON CONFLICT", 1)[1]
    assert "source_id = EXCLUDED.source_id" in conflicto
