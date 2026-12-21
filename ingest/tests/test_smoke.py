"""Tests mínimos de smoke."""

from datamaps_ingest import __version__


def test_version() -> None:
    assert __version__ == "0.1.0"
