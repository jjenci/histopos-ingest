"""El baseline (db/baseline) tiene que ser coherente con las migraciones del repo.

Se busca `db/` como en test_worker: el volumen `/db` del contenedor o el checkout.
Que no aparezca es un FALLO, no un skip."""

from __future__ import annotations

import re
from pathlib import Path

import pytest


def _db() -> Path:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    d = next((d for d in candidatos if (d / "baseline").is_dir()), None)
    assert d is not None, f"no encuentro db/baseline en {candidatos}"
    return d


@pytest.fixture(scope="module")
def db() -> Path:
    return _db()


def _ultima_migracion(db: Path) -> int:
    return max(int(p.name.split("_", 1)[0]) for p in (db / "migrations").glob("*.up.sql"))


def test_version_del_baseline_no_supera_las_migraciones(db: Path) -> None:
    version = int((db / "baseline/VERSION").read_text().strip())
    ultima = _ultima_migracion(db)
    assert version <= ultima, f"VERSION={version} pero la última migración es la {ultima}"
    # Y la migración que declara existe de verdad.
    assert list((db / "migrations").glob(f"{version:03d}_*.up.sql"))


def test_el_esquema_trae_la_tabla_que_la_081_necesita(db: Path) -> None:
    esquema = (db / "baseline/esquema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE geo.entidad_poblacion" in esquema
    assert "schema_migrations" not in re.sub(r"^--.*$", "", esquema, flags=re.MULTILINE), (
        "schema_migrations la crea `migrate force`, no el baseline"
    )


def test_el_esquema_solo_trae_las_extensiones_del_proyecto(db: Path) -> None:
    esquema = (db / "baseline/esquema.sql").read_text(encoding="utf-8")
    ext = set(re.findall(r"CREATE EXTENSION IF NOT EXISTS (\w+)", esquema))
    assert ext == {"postgis", "btree_gist", "pg_trgm", "pgcrypto", "pg_stat_statements"}
    assert "CREATE SCHEMA tiger" not in esquema
    assert "CREATE SCHEMA topology" not in esquema


def test_lo_excluido_no_esta_en_el_esquema(db: Path) -> None:
    esquema = (db / "baseline/esquema.sql").read_text(encoding="utf-8")
    cuerpo = re.sub(r"^--.*$", "", esquema, flags=re.MULTILINE)
    for linea in (db / "baseline/excluir.txt").read_text().splitlines():
        tabla = linea.split("#", 1)[0].strip()
        if tabla:
            assert f"CREATE TABLE {tabla} " not in cuerpo, tabla


def test_las_semillas_cubren_la_lista_y_solo_la_lista(db: Path) -> None:
    semillas = (db / "baseline/semillas.sql").read_text(encoding="utf-8")
    copiadas = re.findall(r"^COPY ([a-z_]+\.[a-z_]+) \(", semillas, flags=re.MULTILINE)
    declaradas = [
        linea.split("#", 1)[0].strip().split(":", 1)[0]
        for linea in (db / "baseline/tablas_semilla.txt").read_text().splitlines()
        if linea.split("#", 1)[0].strip()
    ]
    assert copiadas == declaradas


def test_las_semillas_cierran_el_ciclo_de_licencias(db: Path) -> None:
    semillas = (db / "baseline/semillas.sql").read_text(encoding="utf-8")
    assert "DROP CONSTRAINT raw_sources_licencia_evidencia_check" in semillas
    assert "ADD CONSTRAINT raw_sources_licencia_evidencia_check" in semillas
    assert semillas.index("DROP CONSTRAINT") < semillas.index("ADD CONSTRAINT")


def test_refrescar_matviews_sin_concurrently(db: Path) -> None:
    lineas = [
        linea for linea in (db / "baseline/refrescar_matviews.sql").read_text().splitlines()
        if linea.startswith("REFRESH")
    ]
    assert lineas and all("CONCURRENTLY" not in linea for linea in lineas)
    assert "REFRESH MATERIALIZED VIEW indicadores.catalogo_variante;" in lineas
