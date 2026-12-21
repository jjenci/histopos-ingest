"""Tests de los artefactos de prompt versionados (`ingest/prompts/*.md`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest.prompts import list_prompts, load_prompt, prompts_dir


def test_prompt_imf_carga_con_version_y_bloque_de_sistema() -> None:
    p = load_prompt("imf_mapping_v1")
    assert p.version == "imf-mapping-1"
    assert p.system
    assert p.metadata["modelo_recomendado"] == "claude-opus-5"


def test_bloque_de_sistema_no_arrastra_la_documentacion() -> None:
    """Solo la valla ```text viaja al modelo: el resto del .md es para humanos."""
    p = load_prompt("imf_mapping_v1")
    assert "Taxonomía destino" in p.system          # contenido del prompt
    assert "Qué hacer con la salida" not in p.system  # documentación
    assert "```" not in p.system


def test_prompt_declara_la_taxonomia_real() -> None:
    """Si la taxonomía de la BD crece, el prompt debe actualizarse (y versionarse)."""
    system = load_prompt("imf_mapping_v1").system
    for codigo in ("pib_ppp_per_capita", "epa_tasa_paro", "poblacion", "renta"):
        assert codigo in system


def test_todos_los_prompts_del_repo_son_cargables() -> None:
    artefactos = list_prompts()
    assert artefactos
    assert all(p.version and p.system for p in artefactos)


def test_versiones_unicas_entre_artefactos() -> None:
    versiones = [p.version for p in list_prompts()]
    assert len(set(versiones)) == len(versiones)


def test_falta_prompt_da_error_con_disponibles() -> None:
    with pytest.raises(FileNotFoundError, match="Disponibles"):
        load_prompt("no_existe")


def test_exige_prompt_version(tmp_path: Path) -> None:
    (tmp_path / "x.md").write_text("---\nfoo: bar\n---\n```text\nhola\n```\n", encoding="utf-8")
    with pytest.raises(ValueError, match="prompt_version"):
        load_prompt("x", directory=tmp_path)


def test_exige_bloque_de_sistema(tmp_path: Path) -> None:
    (tmp_path / "x.md").write_text("---\nprompt_version: v1\n---\nsolo prosa\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bloque de sistema"):
        load_prompt("x", directory=tmp_path)


def test_prompts_dir_apunta_al_repo() -> None:
    assert prompts_dir().is_dir()
    assert (prompts_dir() / "imf_mapping_v1.md").exists()
