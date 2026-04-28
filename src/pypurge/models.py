from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path


class ArtifactKind(str, Enum):
    """Kinds of Python artifacts that can be detected and cleaned."""

    VENV = "venv"
    PYCACHE = "pycache"
    MYPY = "mypy"
    PYTEST = "pytest"
    RUFF = "ruff"
    TOX = "tox"
    NOX = "nox"
    HYPOTHESIS = "hypothesis"
    BENCHMARKS = "benchmarks"
    PYRE = "pyre"
    PYTYPE = "pytype"
    EGGS = "eggs"
    EGG_INFO = "egg-info"
    HTMLCOV = "htmlcov"
    PIP_CACHE = "pip-cache"
    UV_CACHE = "uv-cache"
    POETRY_CACHE = "poetry-cache"
    PDM_CACHE = "pdm-cache"

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class Artifact:
    """Represents a discovered Python artifact (venv, cache dir, etc.)."""

    kind: ArtifactKind
    path: Path
    size_bytes: int
    last_modified: datetime
    python_version: str = ""
    is_symlink: bool = False
    is_accessible: bool = True
