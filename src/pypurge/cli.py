from __future__ import annotations

import sys
from pathlib import Path

import click

from pypurge.app import PypurgeApp, SortMode
from pypurge.models import ArtifactKind
from pypurge.scanner import DEFAULT_EXCLUDES


def _parse_kinds(value: str) -> frozenset[ArtifactKind]:
    """Parse a comma-separated list of kind tokens into a frozenset."""
    valid = {k.value: k for k in ArtifactKind}
    result: set[ArtifactKind] = set()
    for raw in value.split(","):
        token = raw.strip().lower()
        if not token:
            continue
        if token not in valid:
            valid_list = ", ".join(sorted(valid.keys()))
            raise click.BadParameter(
                f"Unknown artifact kind: {token!r}. Valid kinds: {valid_list}"
            )
        result.add(valid[token])
    return frozenset(result)


@click.command()
@click.option(
    "-d",
    "--directory",
    type=click.Path(exists=True, file_okay=False, resolve_path=True, path_type=Path),
    default=".",
    help="Directory to scan for artifacts.",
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
    "--types",
    "types_csv",
    default=None,
    help="Comma-separated list of artifact kinds to include (e.g. venv,pycache,mypy).",
)
@click.option(
    "--exclude-types",
    "exclude_types_csv",
    default=None,
    help="Comma-separated list of artifact kinds to exclude.",
)
@click.option(
    "--no-globals",
    is_flag=True,
    help="Skip global package-manager caches (pip/uv/poetry/pdm).",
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
    types_csv: str | None,
    exclude_types_csv: str | None,
    no_globals: bool,
    dry_run: bool,
) -> None:
    """Find and delete Python artifacts (venvs, caches, build dirs)."""
    if full:
        directory = Path.home()

    excludes = DEFAULT_EXCLUDES | frozenset(exclude)

    all_kinds: frozenset[ArtifactKind] = frozenset(ArtifactKind)
    try:
        included = _parse_kinds(types_csv) if types_csv else all_kinds
        excluded = _parse_kinds(exclude_types_csv) if exclude_types_csv else frozenset()
    except click.BadParameter as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(2)

    kinds = frozenset(included - excluded)
    if not kinds:
        click.echo("Error: no artifact kinds selected after filtering.", err=True)
        sys.exit(2)

    app = PypurgeApp(
        scan_directory=directory,
        kinds=kinds,
        exclude=excludes,
        sort=sort,
        dry_run=dry_run,
        include_globals=not no_globals,
    )
    app.run()
