from __future__ import annotations

import asyncio
import os
import shutil
import stat
import sys
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from pathlib import Path

from pypurge.models import Artifact, ArtifactKind
from pypurge.utils import extract_python_version


def _dir_size(path: Path) -> int:
    """Calculate total size of a directory tree."""
    total = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _is_venv(path: Path) -> bool:
    """Check if a directory is a Python venv by looking for pyvenv.cfg."""
    return (path / "pyvenv.cfg").is_file()


def _last_modified(path: Path) -> datetime:
    """Get the last modification time of a directory."""
    try:
        mtime = os.path.getmtime(path)
        return datetime.fromtimestamp(mtime, tz=timezone.utc)
    except OSError:
        return datetime.now(tz=timezone.utc)


DEFAULT_EXCLUDES = frozenset({".git", "node_modules", ".hg", ".svn"})


# Mapping of exact directory names to artifact kinds.
ARTIFACT_DIR_NAMES: dict[str, ArtifactKind] = {
    "__pycache__": ArtifactKind.PYCACHE,
    ".mypy_cache": ArtifactKind.MYPY,
    ".pytest_cache": ArtifactKind.PYTEST,
    ".ruff_cache": ArtifactKind.RUFF,
    ".tox": ArtifactKind.TOX,
    ".nox": ArtifactKind.NOX,
    ".hypothesis": ArtifactKind.HYPOTHESIS,
    ".benchmarks": ArtifactKind.BENCHMARKS,
    ".pyre": ArtifactKind.PYRE,
    ".pytype": ArtifactKind.PYTYPE,
    ".eggs": ArtifactKind.EGGS,
    "htmlcov": ArtifactKind.HTMLCOV,
}


def _classify_dir(name: str, path: Path) -> ArtifactKind | None:
    """Classify a directory by name/contents. Returns None if not an artifact."""
    if name in ARTIFACT_DIR_NAMES:
        return ARTIFACT_DIR_NAMES[name]
    if name.endswith(".egg-info"):
        return ArtifactKind.EGG_INFO
    if _is_venv(path):
        return ArtifactKind.VENV
    return None


async def scan_for_artifacts(
    root: Path,
    kinds: frozenset[ArtifactKind] | None = None,
    exclude: frozenset[str] = DEFAULT_EXCLUDES,
    max_depth: int = 10,
) -> AsyncGenerator[Artifact, None]:
    """Async generator that walks the directory tree and yields discovered artifacts.

    Uses os.scandir for performance. Skips symlinks to avoid cycles.
    Stops recursing into detected artifacts. Handles PermissionError gracefully.
    If `kinds` is None, all kinds are yielded.
    """
    root = root.resolve()

    async def _walk(current: Path, depth: int) -> AsyncGenerator[Artifact, None]:
        if depth > max_depth:
            return

        try:
            entries = await asyncio.to_thread(lambda: list(os.scandir(current)))
        except (PermissionError, OSError):
            return

        dirs: list[os.DirEntry[str]] = []
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    dirs.append(entry)
            except OSError:
                continue

        for d in dirs:
            name = d.name
            dir_path = Path(d.path)

            if name in exclude:
                continue

            is_symlink = d.is_symlink()
            if is_symlink:
                continue

            kind = _classify_dir(name, dir_path)

            if kind is not None:
                if kinds is None or kind in kinds:
                    size = await asyncio.to_thread(_dir_size, dir_path)
                    python_version = (
                        extract_python_version(dir_path) if kind == ArtifactKind.VENV else ""
                    )
                    last_mod = _last_modified(dir_path)

                    yield Artifact(
                        kind=kind,
                        path=dir_path,
                        size_bytes=size,
                        python_version=python_version,
                        last_modified=last_mod,
                        is_symlink=is_symlink,
                        is_accessible=True,
                    )
                # Don't recurse into detected artifacts (regardless of filter)
                continue

            # Recurse into subdirectories
            async for artifact in _walk(dir_path, depth + 1):
                yield artifact

    async for artifact in _walk(root, 0):
        yield artifact


def _global_cache_paths() -> dict[ArtifactKind, Path]:
    """Return per-OS paths for global package-manager caches."""
    home = Path.home()
    paths: dict[ArtifactKind, Path] = {}

    if sys.platform == "win32":
        local_appdata = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        paths[ArtifactKind.PIP_CACHE] = local_appdata / "pip" / "Cache"
        paths[ArtifactKind.UV_CACHE] = local_appdata / "uv" / "cache"
        paths[ArtifactKind.POETRY_CACHE] = appdata / "pypoetry" / "Cache"
        paths[ArtifactKind.PDM_CACHE] = local_appdata / "pdm" / "Cache"
    elif sys.platform == "darwin":
        caches = home / "Library" / "Caches"
        paths[ArtifactKind.PIP_CACHE] = caches / "pip"
        paths[ArtifactKind.UV_CACHE] = caches / "uv"
        paths[ArtifactKind.POETRY_CACHE] = home / "Library" / "Caches" / "pypoetry"
        paths[ArtifactKind.PDM_CACHE] = caches / "pdm"
    else:
        # Linux / other unix
        xdg_cache = Path(os.environ.get("XDG_CACHE_HOME", home / ".cache"))
        xdg_data = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
        paths[ArtifactKind.PIP_CACHE] = xdg_cache / "pip"
        paths[ArtifactKind.UV_CACHE] = xdg_cache / "uv"
        paths[ArtifactKind.POETRY_CACHE] = xdg_cache / "pypoetry"
        paths[ArtifactKind.PDM_CACHE] = xdg_data / "pdm" / "cache"

    return paths


def scan_global_caches(
    kinds: frozenset[ArtifactKind] | None = None,
) -> list[Artifact]:
    """Discover global package-manager caches that exist on this system."""
    results: list[Artifact] = []
    for kind, path in _global_cache_paths().items():
        if kinds is not None and kind not in kinds:
            continue
        if not path.exists() or not path.is_dir():
            continue
        try:
            size = _dir_size(path)
            last_mod = _last_modified(path)
        except OSError:
            continue
        results.append(
            Artifact(
                kind=kind,
                path=path,
                size_bytes=size,
                python_version="",
                last_modified=last_mod,
                is_symlink=False,
                is_accessible=True,
            )
        )
    return results


def _readonly_handler(func, path, _exc_info):
    """Handle readonly files on Windows during shutil.rmtree."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


async def delete_artifact(artifact: Artifact, dry_run: bool = False) -> tuple[bool, str]:
    """Delete an artifact directory.

    Returns (success, error_message).
    """
    if dry_run:
        return True, ""

    try:
        await asyncio.to_thread(
            shutil.rmtree, artifact.path, onerror=_readonly_handler
        )
        return True, ""
    except Exception as e:
        return False, str(e)
