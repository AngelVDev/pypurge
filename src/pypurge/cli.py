from __future__ import annotations

from pathlib import Path

import click

from pypurge.app import PypurgeApp, SortMode
from pypurge.scanner import DEFAULT_EXCLUDES


@click.command()
@click.option(
    "-d",
    "--directory",
    type=click.Path(exists=True, file_okay=False, resolve_path=True, path_type=Path),
    default=".",
    help="Directory to scan for virtual environments.",
)
@click.option(
    "--full",
    is_flag=True,
    help="Scan the entire home directory.",
)
@click.option(
    "-s",
    "--sort",
    type=click.Choice(["size", "date", "path"]),
    default="size",
    help="Initial sort order.",
)
@click.option(
    "--exclude",
    multiple=True,
    help="Directory names to exclude from scanning (can be repeated).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Show what would be deleted without actually deleting.",
)
@click.version_option(package_name="pypurge")
def main(
    directory: Path,
    full: bool,
    sort: str,
    exclude: tuple[str, ...],
    dry_run: bool,
) -> None:
    """Find and delete Python virtual environments."""
    if full:
        directory = Path.home()

    excludes = DEFAULT_EXCLUDES | frozenset(exclude)

    app = PypurgeApp(
        scan_directory=directory,
        exclude=excludes,
        sort=sort,
        dry_run=dry_run,
    )
    app.run()
