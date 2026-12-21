"""Carga de artefactos de prompt versionados (`ingest/prompts/*.md`).

Los prompts de la etapa S4 (mapeo asistido) son **artefactos versionados**, no
cadenas sueltas en el código: se registran en `staging.normalization_runs`
(`prompt_version`, `model_name`) para que un mapeo se pueda reproducir tal cual
se generó. Ver `docs/arquitectura-ingesta-normalizacion.md` §S4 y §6.

Formato del archivo: frontmatter YAML-ligero con `prompt_version` + el bloque de
sistema dentro de la primera valla ```text del documento. El resto del `.md` es
documentación para humanos y no viaja al modelo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
SYSTEM_BLOCK = re.compile(r"```text\n(.*?)```", re.DOTALL)


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    system: str
    metadata: dict[str, str]


def prompts_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "prompts"


def _parse_frontmatter(raw: str) -> dict[str, str]:
    m = FRONTMATTER.match(raw)
    if not m:
        return {}
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return meta


def load_prompt(name: str, *, directory: Path | None = None) -> Prompt:
    """Carga un prompt versionado por nombre de archivo (sin extensión).

    Falla ruidosamente si falta la versión o el bloque de sistema: un prompt sin
    `prompt_version` no se puede registrar en el run, y sin bloque de sistema no
    hay nada que enviar al modelo.
    """
    base = directory or prompts_dir()
    path = base / f"{name}.md"
    if not path.exists():
        disponibles = ", ".join(sorted(p.stem for p in base.glob("*.md"))) or "(ninguno)"
        raise FileNotFoundError(
            f"No existe el prompt {name!r} en {base}. Disponibles: {disponibles}"
        )

    raw = path.read_text(encoding="utf-8")
    meta = _parse_frontmatter(raw)
    version = meta.get("prompt_version", "")
    if not version:
        raise ValueError(f"{path}: falta `prompt_version` en el frontmatter")

    block = SYSTEM_BLOCK.search(raw)
    if not block:
        raise ValueError(f"{path}: falta el bloque de sistema (valla ```text)")

    return Prompt(name=name, version=version, system=block.group(1).strip(), metadata=meta)


def list_prompts(*, directory: Path | None = None) -> list[Prompt]:
    return [load_prompt(p.stem, directory=directory)
            for p in sorted((directory or prompts_dir()).glob("*.md"))]
