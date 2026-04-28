from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.message import Message
from textual.reactive import reactive
from textual.widgets import DataTable, Footer, Label
from textual.widgets._data_table import RowKey

from pypurge.models import Artifact, ArtifactKind
from pypurge.scanner import (
    DEFAULT_EXCLUDES,
    delete_artifact,
    scan_for_artifacts,
    scan_global_caches,
)
from pypurge.utils import format_size, is_safe_to_delete

MARK_SELECTED = "[X]"
MARK_EMPTY = ""


class StatsBar(Horizontal):
    """Top bar showing scan statistics."""

    items_found = reactive(0)
    total_size = reactive(0)
    space_freed = reactive(0)
    selected_count = reactive(0)
    selected_size = reactive(0)
    scanning = reactive(False)

    DEFAULT_CSS = """
    StatsBar {
        dock: top;
        height: 3;
        padding: 1 2;
        background: $primary-background;
    }
    StatsBar Label {
        margin: 0 3 0 0;
    }
    """

    def compose(self) -> ComposeResult:
        yield Label(id="found-label")
        yield Label(id="size-label")
        yield Label(id="selected-label")
        yield Label(id="freed-label")
        yield Label(id="scan-status")

    def watch_items_found(self, value: int) -> None:
        self.query_one("#found-label", Label).update(f"Found: {value}")

    def watch_total_size(self, value: int) -> None:
        self.query_one("#size-label", Label).update(f"Total: {format_size(value)}")

    def _update_selected_label(self) -> None:
        if self.selected_count > 0:
            text = f"Selected: {self.selected_count} ({format_size(self.selected_size)})"
        else:
            text = ""
        self.query_one("#selected-label", Label).update(text)

    def watch_selected_count(self, _value: int) -> None:
        self._update_selected_label()

    def watch_selected_size(self, _value: int) -> None:
        self._update_selected_label()

    def watch_space_freed(self, value: int) -> None:
        freed_text = f"Freed: {format_size(value)}" if value > 0 else ""
        self.query_one("#freed-label", Label).update(freed_text)

    def watch_scanning(self, value: bool) -> None:
        status = "Scanning..." if value else "Done"
        self.query_one("#scan-status", Label).update(status)


class ArtifactFound(Message):
    """Posted when the scanner finds a new artifact."""

    def __init__(self, artifact: Artifact) -> None:
        self.artifact = artifact
        super().__init__()


class ScanComplete(Message):
    """Posted when scanning finishes."""


class DeleteDone(Message):
    """Posted when a single artifact deletion finishes."""

    def __init__(
        self, row_key: RowKey, artifact: Artifact, success: bool, error: str
    ) -> None:
        self.row_key = row_key
        self.artifact = artifact
        self.success = success
        self.error = error
        super().__init__()


class SortMode:
    SIZE = "size"
    DATE = "date"
    PATH = "path"
    _order = [SIZE, DATE, PATH]

    @classmethod
    def next(cls, current: str) -> str:
        idx = cls._order.index(current)
        return cls._order[(idx + 1) % len(cls._order)]


class PypurgeApp(App):
    """TUI application for finding and deleting Python artifacts."""

    TITLE = "pypurge"
    CSS = """
    Screen {
        background: $surface;
    }
    DataTable {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("space", "toggle_select", "Select", key_display="SPC"),
        Binding("x", "delete_marked", "Delete marked", key_display="x"),
        Binding("r", "rescan", "Rescan"),
        Binding("s", "cycle_sort", "Sort"),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("j", "cursor_down", "Down", show=False),
    ]

    def __init__(
        self,
        scan_directory: Path,
        kinds: frozenset[ArtifactKind] | None = None,
        exclude: frozenset[str] = DEFAULT_EXCLUDES,
        sort: str = SortMode.SIZE,
        dry_run: bool = False,
        include_globals: bool = True,
    ):
        super().__init__()
        self.scan_directory = scan_directory
        self.kinds = kinds if kinds is not None else frozenset(ArtifactKind)
        self.exclude = exclude
        self.sort_mode = sort
        self.dry_run = dry_run
        self.include_globals = include_globals
        self._artifacts: dict[RowKey, Artifact] = {}
        self._selected: set[RowKey] = set()
        self._deleting = False

    def compose(self) -> ComposeResult:
        yield StatsBar()
        yield DataTable(cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Type", "Path", "Size", "Python", "Last Modified", "Status")
        self._start_scan()

    def _start_scan(self) -> None:
        self._artifacts.clear()
        self._selected.clear()
        self._deleting = False
        table = self.query_one(DataTable)
        table.clear()
        stats = self.query_one(StatsBar)
        stats.items_found = 0
        stats.total_size = 0
        stats.selected_count = 0
        stats.selected_size = 0
        stats.scanning = True

        # Add globals first (fast, synchronous)
        if self.include_globals:
            for artifact in scan_global_caches(self.kinds):
                self._add_artifact_row(artifact)

        self._run_scanner()

    @work(thread=True)
    def _run_scanner(self) -> None:
        import asyncio

        async def _scan():
            async for artifact in scan_for_artifacts(
                self.scan_directory, self.kinds, self.exclude
            ):
                self.post_message(ArtifactFound(artifact))
            self.post_message(ScanComplete())

        asyncio.run(_scan())

    def _add_artifact_row(self, artifact: Artifact) -> None:
        table = self.query_one(DataTable)
        stats = self.query_one(StatsBar)

        try:
            display_path = str(artifact.path.relative_to(self.scan_directory))
        except ValueError:
            display_path = str(artifact.path)

        row_key = table.add_row(
            artifact.kind.value,
            display_path,
            format_size(artifact.size_bytes),
            artifact.python_version,
            _format_date(artifact.last_modified),
            MARK_EMPTY,
        )
        self._artifacts[row_key] = artifact
        stats.items_found += 1
        stats.total_size += artifact.size_bytes

    def on_artifact_found(self, message: ArtifactFound) -> None:
        self._add_artifact_row(message.artifact)

    def on_scan_complete(self, _message: ScanComplete) -> None:
        stats = self.query_one(StatsBar)
        stats.scanning = False
        self._apply_sort()

    # --- Selection ---

    def action_cursor_up(self) -> None:
        self.query_one(DataTable).action_cursor_up()

    def action_cursor_down(self) -> None:
        self.query_one(DataTable).action_cursor_down()

    def _find_row_index(self, row_key: RowKey) -> int | None:
        """Find the current visual index of a row key."""
        table = self.query_one(DataTable)
        for idx, row in enumerate(table.ordered_rows):
            if row.key == row_key:
                return idx
        return None

    def action_toggle_select(self) -> None:
        if self._deleting:
            return
        table = self.query_one(DataTable)
        if not table.row_count:
            return

        cursor_row = table.cursor_row
        row_key = table.ordered_rows[cursor_row].key
        artifact = self._artifacts.get(row_key)
        if not artifact:
            return

        stats = self.query_one(StatsBar)
        status_col = list(table.columns)[5]

        if row_key in self._selected:
            self._selected.discard(row_key)
            table.update_cell(row_key, status_col, MARK_EMPTY)
            stats.selected_count -= 1
            stats.selected_size -= artifact.size_bytes
        else:
            safe, reason = is_safe_to_delete(artifact)
            if not safe:
                table.update_cell(row_key, status_col, f"Blocked: {reason}")
                return
            self._selected.add(row_key)
            table.update_cell(row_key, status_col, MARK_SELECTED)
            stats.selected_count += 1
            stats.selected_size += artifact.size_bytes

        # Move cursor down after toggling
        if cursor_row < table.row_count - 1:
            table.action_cursor_down()

    # --- Batch delete ---

    def action_delete_marked(self) -> None:
        if self._deleting or not self._selected:
            return
        self._deleting = True
        # Snapshot the set so we don't mutate while iterating
        to_delete = set(self._selected)
        for row_key in to_delete:
            artifact = self._artifacts.get(row_key)
            if artifact:
                self._update_row_status(row_key, "Deleting...")
                self._do_delete(row_key, artifact)

    def _update_row_status(self, row_key: RowKey, text: str) -> None:
        table = self.query_one(DataTable)
        status_col = list(table.columns)[5]
        try:
            table.update_cell(row_key, status_col, text)
        except Exception:
            pass

    @work(thread=True)
    def _do_delete(self, row_key: RowKey, artifact: Artifact) -> None:
        import asyncio

        success, error = asyncio.run(delete_artifact(artifact, dry_run=self.dry_run))
        self.post_message(DeleteDone(row_key, artifact, success, error))

    def on_delete_done(self, message: DeleteDone) -> None:
        table = self.query_one(DataTable)
        stats = self.query_one(StatsBar)
        row_key = message.row_key
        artifact = message.artifact

        if message.success:
            if self.dry_run:
                self._update_row_status(row_key, "DRY RUN")
            else:
                self._selected.discard(row_key)
                try:
                    table.remove_row(row_key)
                except Exception:
                    pass
                self._artifacts.pop(row_key, None)
                stats.space_freed += artifact.size_bytes
                stats.items_found = max(0, stats.items_found - 1)
                stats.total_size = max(0, stats.total_size - artifact.size_bytes)
        else:
            self._update_row_status(row_key, f"Error: {message.error[:40]}")
            self._selected.discard(row_key)

        # Update selected counters
        stats.selected_count = len(self._selected)
        stats.selected_size = sum(
            self._artifacts[k].size_bytes for k in self._selected if k in self._artifacts
        )

        # If no more pending deletes, unlock
        if not self._selected:
            self._deleting = False

    # --- Sort / Rescan / Quit ---

    def action_rescan(self) -> None:
        self._start_scan()

    def action_cycle_sort(self) -> None:
        self.sort_mode = SortMode.next(self.sort_mode)
        self._apply_sort()

    def _apply_sort(self) -> None:
        table = self.query_one(DataTable)
        if not self._artifacts:
            return

        if self.sort_mode == SortMode.SIZE:
            col_idx = 2
            reverse = True
        elif self.sort_mode == SortMode.DATE:
            col_idx = 4
            reverse = True
        else:  # PATH
            col_idx = 1
            reverse = False

        col_key = list(table.columns)[col_idx]
        table.sort(col_key, reverse=reverse)

    def action_quit(self) -> None:
        self.exit()


def _format_date(dt: datetime) -> str:
    """Format a datetime for display in the table."""
    now = datetime.now(tz=timezone.utc)
    delta = now - dt
    if delta.days == 0:
        return "today"
    if delta.days == 1:
        return "yesterday"
    if delta.days < 30:
        return f"{delta.days}d ago"
    if delta.days < 365:
        months = delta.days // 30
        return f"{months}mo ago"
    years = delta.days // 365
    return f"{years}y ago"
