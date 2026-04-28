from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class VenvInfo:
    """Represents a discovered Python virtual environment."""

    path: Path
    size_bytes: int
    python_version: str
    last_modified: datetime
    is_symlink: bool = False
    is_accessible: bool = True
