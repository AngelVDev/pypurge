from __future__ import annotations

import os
import sys
from pathlib import Path

from pypurge.models import Artifact, ArtifactKind


def format_size(size_bytes: int) -> str:
    """Format bytes into a human-readable string (e.g. '1.5 GB')."""
    if size_bytes < 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(size_bytes) < 1024:
            if unit == "B":
                return f"{size_bytes} {unit}"
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024  # type: ignore[assignment]
    return f"{size_bytes:.1f} PB"


def parse_pyvenv_cfg(venv_path: Path) -> dict[str, str]:
    """Parse pyvenv.cfg from a venv directory into a dict of key=value pairs."""
    cfg_file = venv_path / "pyvenv.cfg"
    result: dict[str, str] = {}
    try:
        for line in cfg_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, _, value = line.partition("=")
                result[key.strip()] = value.strip()
    except OSError:
        pass
    return result


def extract_python_version(venv_path: Path) -> str:
    """Extract the Python version string from a venv's pyvenv.cfg."""
    cfg = parse_pyvenv_cfg(venv_path)
    # Try common keys
    for key in ("version", "version_info"):
        if key in cfg:
            return cfg[key]
    # Fallback: try to parse from 'home' path
    home = cfg.get("home", "")
    if home:
        name = Path(home).name
        if "python" in name.lower():
            return name
    return "unknown"


_SYSTEM_PREFIXES: set[str] = set()


def _build_system_prefixes() -> set[str]:
    if _SYSTEM_PREFIXES:
        return _SYSTEM_PREFIXES
    for attr in ("prefix", "base_prefix", "exec_prefix", "base_exec_prefix"):
        p = getattr(sys, attr, None)
        if p:
            _SYSTEM_PREFIXES.add(os.path.normcase(os.path.realpath(p)))
    # Common system paths
    if sys.platform == "win32":
        _SYSTEM_PREFIXES.add(os.path.normcase("C:\\Windows"))
        _SYSTEM_PREFIXES.add(os.path.normcase("C:\\Program Files"))
        _SYSTEM_PREFIXES.add(os.path.normcase("C:\\Program Files (x86)"))
    else:
        _SYSTEM_PREFIXES.update({"/usr", "/usr/local", "/System", "/opt"})
    return _SYSTEM_PREFIXES


def _is_in_system_dir(path: Path) -> tuple[bool, str]:
    real = os.path.normcase(os.path.realpath(path))
    for sp in _build_system_prefixes():
        sp_norm = os.path.normcase(sp)
        if real == sp_norm or real.startswith(sp_norm + os.sep):
            return True, sp
    return False, ""


def is_safe_to_delete(artifact: Artifact) -> tuple[bool, str]:
    """Check whether an artifact is safe to delete. Returns (safe, reason)."""
    path = artifact.path
    real = os.path.normcase(os.path.realpath(path))

    if artifact.kind == ArtifactKind.VENV:
        # Don't delete running interpreter's venv
        current_prefix = os.path.normcase(os.path.realpath(sys.prefix))
        if real == current_prefix:
            return False, "This is the currently active Python environment"

        in_system, sp = _is_in_system_dir(path)
        if in_system:
            return False, f"Path is inside system directory: {sp}"

        if not (path / "pyvenv.cfg").exists():
            return False, "Not a valid venv (no pyvenv.cfg)"

        return True, ""

    # Non-venv artifacts: only system-dir guard.
    in_system, sp = _is_in_system_dir(path)
    if in_system:
        return False, f"Path is inside system directory: {sp}"

    if not path.exists():
        return False, "Path no longer exists"

    return True, ""
