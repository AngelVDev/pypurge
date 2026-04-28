from __future__ import annotations

import asyncio
import os
import shutil
import stat
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from pathlib import Path

from pypurge.models import VenvInfo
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


DEFAULT_EXCLUDES = frozenset({".git", "node_modules", "__pycache__", ".hg", ".svn"})


async def scan_for_venvs(
    root: Path,
    exclude: frozenset[str] = DEFAULT_EXCLUDES,
    max_depth: int = 10,
) -> AsyncGenerator[VenvInfo, None]:
    """Async generator that walks the directory tree and yields discovered venvs.

    Uses os.scandir for performance. Skips symlinks to avoid cycles.
    Stops recursing into detected venvs. Handles PermissionError gracefully.
    """
    root = root.resolve()

    async def _walk(current: Path, depth: int) -> AsyncGenerator[VenvInfo, None]:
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

            if _is_venv(dir_path):
                size = await asyncio.to_thread(_dir_size, dir_path)
                python_version = extract_python_version(dir_path)
                last_mod = _last_modified(dir_path)

                yield VenvInfo(
                    path=dir_path,
                    size_bytes=size,
                    python_version=python_version,
                    last_modified=last_mod,
                    is_symlink=is_symlink,
                    is_accessible=True,
                )
                # Don't recurse into venvs
                continue

            # Recurse into subdirectories
            async for venv in _walk(dir_path, depth + 1):
                yield venv

    async for venv in _walk(root, 0):
        yield venv


def _readonly_handler(func, path, _exc_info):
    """Handle readonly files on Windows during shutil.rmtree."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


async def delete_venv(venv: VenvInfo, dry_run: bool = False) -> tuple[bool, str]:
    """Delete a virtual environment directory.

    Returns (success, error_message).
    """
    if dry_run:
        return True, ""

    try:
        await asyncio.to_thread(
            shutil.rmtree, venv.path, onerror=_readonly_handler
        )
        return True, ""
    except Exception as e:
        return False, str(e)
