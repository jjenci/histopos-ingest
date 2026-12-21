"""`prerrequisitos.comprobar`: que un paso saltado falle con un mensaje que diga qué
ejecutar. Sin Postgres: la conexión es un doble que responde por el texto del SQL."""

from __future__ import annotations

from pathlib import Path

import click
import pytest

from datamaps_ingest import prerrequisitos


class _Cursor:
    def __init__(self, respuestas: dict[str, list]):
        self._r = respuestas
        self._filas: list = []

    def execute(self, sql: str, params=None) -> None:
        for clave, filas in self._r.items():
            if clave in sql:
                self._filas = list(filas)
                return
        raise AssertionError(f"SQL inesperado: {sql}")

    def fetchone(self):
        return self._filas[0] if self._filas else None

    def fetchall(self):
        return self._filas

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


class _Conn:
    def __init__(self, *, version=143, dirty=False, tabla=True, fuentes=None):
        presentes = prerrequisitos.FUENTES_BASE if fuentes is None else fuentes
        self._respuestas = {
            "to_regclass('public.schema_migrations')": [(tabla,)],
            "SELECT version, dirty FROM schema_migrations": [(version, dirty)],
            "FROM raw.raw_sources": [(f,) for f in presentes],
        }

    def cursor(self) -> _Cursor:
        return _Cursor(self._respuestas)


@pytest.fixture
def migraciones(tmp_path: Path, monkeypatch) -> Path:
    d = tmp_path / "migrations"
    d.mkdir()
    for n in (1, 2, 143):
        (d / f"{n:03d}_x.up.sql").write_text("select 1;")
        (d / f"{n:03d}_x.down.sql").write_text("select 1;")
    monkeypatch.setattr(prerrequisitos, "CANDIDATOS_MIGRACIONES", (d,))
    monkeypatch.delenv(prerrequisitos.ESCAPE_ENV, raising=False)
    return d


def test_version_repo_es_el_mayor_numero(migraciones: Path) -> None:
    assert prerrequisitos.version_repo(migraciones) == 143


def test_al_dia_no_lanza(migraciones) -> None:
    prerrequisitos.comprobar(_Conn(version=143), catalogo=True)


def test_sin_esquema_pide_bootstrap(migraciones) -> None:
    with pytest.raises(click.ClickException, match="db/bootstrap.sh"):
        prerrequisitos.comprobar(_Conn(tabla=False))


def test_esquema_atrasado_pide_migrate_up(migraciones) -> None:
    with pytest.raises(click.ClickException, match=r"v120.*v143.*migrate up"):
        prerrequisitos.comprobar(_Conn(version=120))


def test_esquema_sucio_pide_force(migraciones) -> None:
    with pytest.raises(click.ClickException, match="migrate force 143"):
        prerrequisitos.comprobar(_Conn(version=143, dirty=True))


def test_esquema_adelantado_solo_avisa(migraciones, capsys) -> None:
    prerrequisitos.comprobar(_Conn(version=150))
    assert "v150" in capsys.readouterr().err


def test_catalogo_sin_cargar_pide_catalog_load(migraciones) -> None:
    with pytest.raises(click.ClickException, match="catalog-load"):
        prerrequisitos.comprobar(_Conn(fuentes=["ign_cnig_lineas_limite"]), catalogo=True)


def test_sin_catalogo_no_se_mira_el_catalogo(migraciones) -> None:
    prerrequisitos.comprobar(_Conn(fuentes=[]))


def test_variable_de_escape(migraciones, monkeypatch) -> None:
    monkeypatch.setenv(prerrequisitos.ESCAPE_ENV, "1")
    prerrequisitos.comprobar(_Conn(tabla=False), catalogo=True)


def test_sin_directorio_de_migraciones_solo_mira_el_catalogo(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(prerrequisitos, "CANDIDATOS_MIGRACIONES", (tmp_path / "no",))
    monkeypatch.delenv(prerrequisitos.ESCAPE_ENV, raising=False)
    prerrequisitos.comprobar(_Conn(tabla=False))
    with pytest.raises(click.ClickException, match="catalog-load"):
        prerrequisitos.comprobar(_Conn(tabla=False, fuentes=[]), catalogo=True)
