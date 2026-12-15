"""Search windows: find a column in the whole database, or jump to one in a result."""

from __future__ import annotations

from typing import Any, Sequence

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.css.query import NoMatches
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Static

from querydeck.database import ColumnHit

MAX_SHOWN = 500
"""Rows listed at once; typing narrows the list, so more would only slow it down."""


def match_columns(hits: Sequence[ColumnHit], term: str) -> list[ColumnHit]:
    """Filter by column name, "table.column" or comment; best matches first."""
    term = term.strip().casefold()
    if not term:
        return list(hits)
    ranked: list[tuple[int, ColumnHit]] = []
    for hit in hits:
        column = hit.column.casefold()
        if column == term:
            rank = 0
        elif column.startswith(term):
            rank = 1
        elif term in column:
            rank = 2
        elif term in f"{hit.table}.{hit.column}".casefold():
            rank = 3
        elif term in (hit.comment or "").casefold():
            rank = 4
        else:
            continue
        ranked.append((rank, hit))
    ranked.sort(key=lambda pair: pair[0])  # stable: keeps table order inside each rank
    return [hit for _, hit in ranked]


def match_names(names: Sequence[tuple[int, str]], term: str) -> list[tuple[int, str]]:
    """Filter result columns by name; names starting with the term come first."""
    term = term.strip().casefold()
    if not term:
        return list(names)
    found = [item for item in names if term in item[1].casefold()]
    found.sort(key=lambda item: not item[1].casefold().startswith(term))
    return found


class PickTable(DataTable):
    """List where Enter or a double click picks the highlighted row."""

    BINDINGS = [Binding("enter", "choose", "Escolher")]

    class Chosen(Message):
        pass

    def action_choose(self) -> None:
        if self.row_count:
            self.post_message(self.Chosen())

    def on_click(self, event: events.Click) -> None:
        if event.chain >= 2 and event.style.meta.get("row", -1) >= 0:
            self.call_after_refresh(self.action_choose)


class PickerScreen(ModalScreen[Any]):
    """Filter box plus a list; Enter returns the highlighted item."""

    CSS = """
    PickerScreen { align: center middle; background: $background 70%; }
    .picker { width: 90%; height: 90%; padding: 0 1; border: round $accent; background: $surface; }
    .picker-heading { height: 1; color: $accent; text-style: bold; }
    .picker-filter { margin: 1 0; }
    .picker-table { height: 1fr; }
    .picker-help { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "close", "Fechar"),
        # Priority so the arrows move through the list while typing in the filter.
        Binding("up", "cursor(-1)", "Anterior", priority=True),
        Binding("down", "cursor(1)", "Próxima", priority=True),
    ]

    placeholder = "Filtrar"
    headers: tuple[str, ...] = ()
    help_text = "↑/↓ navegar  •  Enter ou duplo clique escolher  •  Esc limpar/fechar"

    def __init__(self, items: Sequence[Any] | None = None) -> None:
        super().__init__()
        # None means "still loading". Names avoid Textual's own attributes.
        self._items: list[Any] | None = None if items is None else list(items)
        self.found: list[Any] = []
        self.load_error: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="picker"):
            yield Static(classes="picker-heading")
            yield Input(placeholder=self.placeholder, classes="picker-filter")
            yield PickTable(zebra_stripes=True, cursor_type="row", classes="picker-table")
            yield Static(self.help_text, classes="picker-help")

    def on_mount(self) -> None:
        self.query_one(PickTable).add_columns(*self.headers)
        self.refresh_list()
        self.query_one(Input).focus()

    # --- for subclasses -----------------------------------------------------------

    def filter_items(self, items: list[Any], term: str) -> list[Any]:
        raise NotImplementedError

    def row_for(self, item: Any) -> tuple[Any, ...]:
        raise NotImplementedError

    def describe(self, items: list[Any]) -> str:
        raise NotImplementedError

    # --- loading ------------------------------------------------------------------

    def set_items(self, items: Sequence[Any]) -> None:
        self._items = list(items)
        self._refresh_if_open()

    def show_error(self, message: str) -> None:
        self.load_error = message
        self._refresh_if_open()

    def _refresh_if_open(self) -> None:
        # Items may arrive from a worker after the window was closed.
        try:
            self.refresh_list()
        except NoMatches:
            pass

    # --- list ---------------------------------------------------------------------

    def refresh_list(self) -> None:
        heading = self.query_one(".picker-heading", Static)
        table = self.query_one(PickTable)
        table.clear()
        self.found = []
        if self.load_error:
            heading.update(Text(self.load_error, style="red"))
            return
        if self._items is None:
            heading.update(Text("Carregando…", style="dim italic"))
            return
        self.found = self.filter_items(self._items, self.query_one(Input).value)
        shown = self.found[:MAX_SHOWN]
        for item in shown:
            table.add_row(*self.row_for(item))
        text = self.describe(self._items)
        if len(self.found) != len(self._items):
            text += f"  •  {len(self.found)} encontradas"
        if len(shown) < len(self.found):
            text += f"  •  mostrando {len(shown)} (digite mais para filtrar)"
        heading.update(text)

    def selected(self) -> Any | None:
        table = self.query_one(PickTable)
        if not 0 <= table.cursor_row < min(len(self.found), MAX_SHOWN):
            return None
        return self.found[table.cursor_row]

    @on(Input.Changed)
    def _filter_changed(self) -> None:
        self.refresh_list()

    @on(Input.Submitted)
    @on(PickTable.Chosen)
    def _choose(self) -> None:
        item = self.selected()
        if item is not None:
            self.dismiss(item)

    def action_cursor(self, step: int) -> None:
        table = self.query_one(PickTable)
        if step < 0:
            table.action_cursor_up()
        else:
            table.action_cursor_down()

    def action_close(self) -> None:
        # First Esc clears the filter, the next one closes the window.
        search = self.query_one(Input)
        if search.value:
            search.value = ""
        else:
            self.dismiss(None)


class ColumnSearchScreen(PickerScreen):
    """Find a column anywhere in the connected database."""

    placeholder = "Coluna, tabela.coluna ou comentário (ex.: venc)"
    headers = ("Tabela", "Coluna", "Tipo", "Comentário")

    def filter_items(self, items: list[ColumnHit], term: str) -> list[ColumnHit]:
        return match_columns(items, term)

    def row_for(self, item: ColumnHit) -> tuple[Any, ...]:
        many_schemas = len({hit.schema for hit in self._items or []}) > 1
        table = f"{item.schema}.{item.table}" if many_schemas and item.schema else item.table
        return (
            Text(table, style="dim"),
            Text(item.column, style="bold"),
            Text(item.type.lower(), style="cyan"),
            Text((item.comment or "").replace("\n", " ")),
        )

    def describe(self, items: list[ColumnHit]) -> str:
        tables = len({(hit.schema, hit.table) for hit in items})
        return f"Colunas do banco  •  {len(items)} colunas em {tables} tabelas"


class ColumnJumpScreen(PickerScreen):
    """Pick a column of the current result to scroll to it."""

    placeholder = "Nome da coluna do resultado"
    headers = ("#", "Coluna")

    def filter_items(self, items: list[tuple[int, str]], term: str) -> list[tuple[int, str]]:
        return match_names(items, term)

    def row_for(self, item: tuple[int, str]) -> tuple[Any, ...]:
        index, name = item
        return Text(str(index + 1), style="dim", justify="right"), Text(name, style="bold")

    def describe(self, items: list[tuple[int, str]]) -> str:
        return f"Ir para a coluna  •  {len(items)} colunas no resultado"
