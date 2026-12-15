from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from rich.syntax import Syntax
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Static

HISTORY_FILE = Path(os.environ.get("XDG_DATA_HOME") or "~/.local/share").expanduser() / "querydeck" / "history.json"
MAX_ENTRIES = 100


@dataclass
class HistoryEntry:
    sql: str
    database: str
    executed_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    rows: int | None = None
    elapsed_ms: float | None = None
    error: str | None = None


class QueryHistory:
    """Last executed queries, newest first, shared by every QueryDeck session."""

    def __init__(self, path: Path | None = None, limit: int = MAX_ENTRIES) -> None:
        self.path = path or HISTORY_FILE
        self.limit = limit

    def load(self) -> list[HistoryEntry]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [HistoryEntry(**item) for item in raw]
        except (OSError, ValueError, TypeError):
            # A missing or damaged file must never stop the app from opening.
            return []

    def add(self, entry: HistoryEntry) -> None:
        # Re-read the file so two open QueryDeck windows don't erase each other.
        entries = [
            old for old in self.load() if not (old.sql == entry.sql and old.database == entry.database)
        ]
        entries.insert(0, entry)
        self._save(entries[: self.limit])

    def _save(self, entries: list[HistoryEntry]) -> None:
        # Queries may contain customer data, so only the owner can read the file.
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = self.path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump([asdict(entry) for entry in entries], file, ensure_ascii=False, indent=1)
        os.replace(temporary, self.path)


def format_when(executed_at: str, now: datetime | None = None) -> str:
    try:
        moment = datetime.fromisoformat(executed_at)
    except ValueError:
        return executed_at
    today = (now or datetime.now()).date()
    if moment.date() == today:
        return f"hoje {moment:%H:%M}"
    if moment.date() == today - timedelta(days=1):
        return f"ontem {moment:%H:%M}"
    return f"{moment:%d/%m %H:%M}"


def _summary(entry: HistoryEntry) -> Text:
    if entry.error:
        return Text("erro", style="red")
    if entry.rows is None:
        return Text("ok", style="green")
    return Text(f"{entry.rows} linhas • {entry.elapsed_ms or 0:.0f} ms", style="dim")


class HistoryTable(DataTable):
    """History list where Enter or a double click picks the query."""

    BINDINGS = [Binding("enter", "choose", "Usar consulta")]

    class Chosen(Message):
        pass

    def action_choose(self) -> None:
        if self.row_count:
            self.post_message(self.Chosen())

    def on_click(self, event: events.Click) -> None:
        if event.chain >= 2 and event.style.meta.get("row", -1) >= 0:
            self.call_after_refresh(self.action_choose)


class HistoryScreen(ModalScreen[str | None]):
    """Search previous queries and send one back to the editor."""

    CSS = """
    HistoryScreen { align: center middle; background: $background 70%; }
    #history { width: 90%; height: 90%; padding: 0 1; border: round $accent; background: $surface; }
    #history-title { height: 1; color: $accent; text-style: bold; }
    #history-filter { margin: 1 0; }
    #history-table { height: 1fr; }
    #history-preview { height: 8; margin-top: 1; padding: 0 1; border-top: solid $primary-darken-2; overflow-y: auto; }
    #history-help { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "close", "Fechar"),
        # Priority so the arrows move through the list while typing in the filter.
        Binding("up", "cursor(-1)", "Anterior", priority=True),
        Binding("down", "cursor(1)", "Próxima", priority=True),
    ]

    def __init__(self, entries: list[HistoryEntry]) -> None:
        super().__init__()
        self.entries = entries
        # Not "visible": that name is a Textual DOM property on every screen.
        self.filtered: list[HistoryEntry] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="history"):
            yield Static(id="history-title")
            yield Input(placeholder="Filtrar por texto da consulta ou banco", id="history-filter")
            yield HistoryTable(id="history-table", zebra_stripes=True, cursor_type="row")
            yield Static(id="history-preview")
            yield Static("↑/↓ navegar  •  Enter ou duplo clique usar no editor  •  Esc fechar", id="history-help")

    def on_mount(self) -> None:
        self.query_one(HistoryTable).add_columns("Quando", "Banco", "Resultado", "Consulta")
        self.refresh_entries()
        self.query_one("#history-filter", Input).focus()

    def refresh_entries(self) -> None:
        term = self.query_one("#history-filter", Input).value.strip().casefold()
        self.filtered = [
            entry for entry in self.entries if term in entry.sql.casefold() or term in entry.database.casefold()
        ]
        title = f"Histórico  •  {len(self.entries)} consultas"
        if len(self.filtered) != len(self.entries):
            title += f"  •  {len(self.filtered)} no filtro"
        self.query_one("#history-title", Static).update(title)

        table = self.query_one(HistoryTable)
        table.clear()
        for entry in self.filtered:
            table.add_row(
                Text(format_when(entry.executed_at), style="dim"),
                entry.database,
                _summary(entry),
                " ".join(entry.sql.split()),
            )
        self._show_preview()

    def selected(self) -> HistoryEntry | None:
        table = self.query_one(HistoryTable)
        if not self.filtered or not 0 <= table.cursor_row < len(self.filtered):
            return None
        return self.filtered[table.cursor_row]

    def _show_preview(self) -> None:
        preview = self.query_one("#history-preview", Static)
        entry = self.selected()
        if entry is None:
            preview.update(Text("Nenhuma consulta encontrada.", style="dim"))
        elif entry.error:
            preview.update(Text.assemble(entry.sql, "\n\n", (entry.error, "red")))
        else:
            preview.update(Syntax(entry.sql, "sql", word_wrap=True, background_color="default"))

    @on(Input.Changed, "#history-filter")
    def _filter_changed(self) -> None:
        self.refresh_entries()

    @on(DataTable.RowHighlighted, "#history-table")
    def _row_highlighted(self) -> None:
        self._show_preview()

    @on(Input.Submitted, "#history-filter")
    @on(HistoryTable.Chosen)
    def _choose(self) -> None:
        entry = self.selected()
        if entry is not None:
            self.dismiss(entry.sql)

    def action_cursor(self, step: int) -> None:
        table = self.query_one(HistoryTable)
        if step < 0:
            table.action_cursor_up()
        else:
            table.action_cursor_down()

    def action_close(self) -> None:
        # First Esc clears the filter, the next one closes the window.
        search = self.query_one("#history-filter", Input)
        if search.value:
            search.value = ""
        else:
            self.dismiss(None)
