"""`ingest-geo --desde-dir`: la copia local de es-atlas se lee sin red y trae España entera."""

from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest.sources import esatlas

FIXTURES = Path(__file__).parent / "fixtures" / "esatlas"


def test_version_fijada() -> None:
    assert "@latest" not in esatlas.BASE_URL
    assert esatlas.ESATLAS_VERSION in esatlas.BASE_URL


def test_desde_dir_no_toca_la_red(tmp_path: Path, monkeypatch) -> None:
    def _no(*a, **k):
        raise AssertionError("ingest-geo --desde-dir no debe descargar nada")

    monkeypatch.setattr(esatlas.requests, "get", _no)
    for f in esatlas.FICHEROS:
        assert esatlas._download(f, tmp_path / "cache", FIXTURES) == FIXTURES / f


def test_desde_dir_sin_ficheros_falla_claro(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="--desde-dir"):
        esatlas._download("provinces.json", tmp_path, tmp_path)


def test_la_copia_local_trae_espana_entera() -> None:
    """es-atlas trae una CCAA y una provincia de más («territorio no asociado»);
    la carga descarta la provincia sin CCAA y los municipios sin provincia."""
    pytest.importorskip("geopandas")
    assert len(esatlas.fetch_ccaa(Path("/nonexistent"), FIXTURES)) == 20
    assert len(esatlas.fetch_provincias(Path("/nonexistent"), FIXTURES)) == 53
    assert len(esatlas.fetch_municipios(Path("/nonexistent"), FIXTURES)) >= 8100
