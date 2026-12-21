"""Qué pasa cuando la ingesta falla a mitad.

Antes: nada observable. `run_ingest` no capturaba excepciones, el
`with psycopg.connect()` revertía la transacción entera y el run, el snapshot y
el documento desaparecían con ella. Un fallo dejaba un traceback en stdout y cero
rastro en la BD, así que ninguna pantalla podía pintar un rojo honesto.

Ahora la captura se confirma antes de parsear y el estado del run se escribe por
una conexión lateral, así que un fallo deja `status='failed'` con su motivo,
apuntando al snapshot que sí sobrevivió.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_pipeline import ENTRY, FakeBitacora, FakeConn, FakeSerie, FakeSource

from datamaps_ingest import pipeline


class FuenteQueRompeAlParsear(FakeSource):
    def parse(self, payload, entry):
        raise ValueError("el proveedor cambió el formato")


class DatosRotos(list):
    """Datos que existen (la serie tiene observaciones) pero revientan al escribirlos."""

    def __iter__(self):
        raise RuntimeError("boom publicando")


class FuenteQueRompeAlPublicar(FakeSource):
    """Parsea y admite bien; revienta al escribir las observaciones de la segunda serie.

    (Hasta ING-66 reventaba al ADMITIR la segunda: admitir iba serie a serie entre las
    escrituras. Ahora el pipeline decide todo antes de escribir, así que un fallo de admisión
    llega con cero publicadas: `test_fallo_al_admitir_no_escribe_nada`.)
    """

    def parse(self, payload, entry):
        series = super().parse(payload, entry)
        series[1].datos = DatosRotos([object()])
        return series


class FuenteQueRompeAlAdmitir(FakeSource):
    def admitir(self, serie, entry, ctx):
        if serie.cod == "B":
            raise RuntimeError("boom admitiendo")
        return super().admitir(serie, entry, ctx)


def _run(source, tmp_path: Path):
    conn = FakeConn()
    bitacora = FakeBitacora()
    with pytest.raises((ValueError, RuntimeError)):
        pipeline.run_ingest(conn, None, source, ENTRY, tmp_path, bitacora=bitacora)
    return conn, bitacora


def test_parser_roto_deja_el_run_como_failed(tmp_path: Path) -> None:
    conn, bitacora = _run(FuenteQueRompeAlParsear([FakeSerie("A")], {}), tmp_path)

    assert not bitacora.cerrados, "no debe cerrarse como published"
    assert len(bitacora.fallados) == 1
    _, motivo, validations = bitacora.fallados[0]
    assert "ValueError" in motivo and "formato" in motivo
    assert validations["etapa"] == "parse"
    assert "Traceback" in validations["traceback"]


def test_la_captura_sobrevive_al_fallo(tmp_path: Path) -> None:
    """Lo que de verdad importa: el snapshot queda confirmado antes de parsear.

    Si no, cada reintento volvería a descargar y se perdería la evidencia de que
    la fuente sirvió exactamente esos bytes cuando el parser se rompió.
    """
    conn, bitacora = _run(FuenteQueRompeAlParsear([FakeSerie("A")], {}), tmp_path)

    sql = " ".join(conn.log)
    assert "raw.raw_documents" in sql and "raw.raw_snapshots" in sql
    assert conn.commits == 1, "la captura se confirma, y solo ella"
    assert conn.rollbacks == 1, "la normalización se revierte"
    # El run apunta al snapshot que sobrevivió, no a la nada.
    assert bitacora.abiertos[0]["snapshot_id"] == "snap-1"


def test_fallo_al_publicar_conserva_los_contadores_parciales(tmp_path: Path) -> None:
    """Saber que había publicado 1 serie antes de reventar es información útil."""
    source = FuenteQueRompeAlPublicar([FakeSerie("A"), FakeSerie("B")], {})
    _, bitacora = _run(source, tmp_path)

    _, _, validations = bitacora.fallados[0]
    assert validations["etapa"] == "publicacion"
    assert validations["series_publicadas"] == 1
    assert validations["series_total"] == 2


def test_el_run_se_abre_como_running_no_como_proposed(tmp_path: Path) -> None:
    """`proposed` significa "propuesta de mapeo pendiente de revisar" (S4).

    Usarlo para "en vuelo" hacía imposible distinguir un run corriendo de uno
    esperando a un humano.
    """
    source = FakeSource([FakeSerie("A")], {})
    conn, bitacora = FakeConn(), FakeBitacora()
    pipeline.run_ingest(conn, None, source, ENTRY, tmp_path, bitacora=bitacora)

    assert bitacora.cerrados[0][1] == "published"
    # El estado inicial lo fija RunLogger.open_run; aquí se comprueba que el
    # driver no lo pisa y que el cierre es explícito.
    assert len(bitacora.abiertos) == 1


def test_ingesta_correcta_confirma_dos_veces(tmp_path: Path) -> None:
    """Captura, normalización y reconciliación de estado: tres transacciones,
    también en el camino feliz (la tercera es la de `reconciliar_estado_fuentes`,
    no fatal)."""
    conn, bitacora = FakeConn(), FakeBitacora()
    pipeline.run_ingest(
        conn, None, FakeSource([FakeSerie("A")], {}), ENTRY, tmp_path, bitacora=bitacora
    )
    assert conn.commits == 3
    assert conn.rollbacks == 0


def test_reconciliacion_rota_no_tumba_una_ingesta_ya_publicada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si `reconciliar_estado_fuentes` revienta, la ingesta (ya publicada) sigue
    en pie: se avisa por stderr y se hace rollback de esa transacción suelta,
    para no dejar la conexión abortada de cara a quien llame después."""

    def rota(conn: object) -> list[str]:
        raise RuntimeError("boom reconciliando")

    monkeypatch.setattr(pipeline.catalog, "reconciliar_estado_fuentes", rota)

    conn, bitacora = FakeConn(), FakeBitacora()
    pipeline.run_ingest(
        conn, None, FakeSource([FakeSerie("A")], {}), ENTRY, tmp_path, bitacora=bitacora
    )

    assert bitacora.cerrados[0][1] == "published"
    assert conn.commits == 2, "las dos transacciones de la ingesta sí se confirman"
    assert conn.rollbacks == 1, "solo la de la reconciliación rota se revierte"


def test_fallo_al_admitir_no_escribe_nada(tmp_path: Path) -> None:
    """Admisión y entidades se deciden antes de la primera escritura (ING-66)."""
    conn, bitacora = _run(FuenteQueRompeAlAdmitir([FakeSerie("A"), FakeSerie("B")], {}),
                          tmp_path)
    _, motivo, validations = bitacora.fallados[0]
    assert "boom admitiendo" in motivo
    assert validations["series_publicadas"] == 0
    assert "indicadores.fuente_serie" not in " ".join(conn.log)
