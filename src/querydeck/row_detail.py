from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static


def format_detail_value(value: Any) -> Text:
    """Render a value in full, unlike the table cells which stay on one line."""
    if value is None:
        return Text("NULL", style="italic dim")
    if isinstance(value, bool):
        return Text(str(value).lower(), style="cyan")
    if isinstance(value, (int, float, Decimal)):
        return Text(str(value), style="bright_cyan")
    if isinstance(value, (bytes, bytearray, memoryview)):
        return Text(f"<{len(value)} bytes>", style="dim")
    if isinstance(value, (dict, list)):
        return Text(json.dumps(value, indent=2, ensure_ascii=False, default=str))
    if isinstance(value, str):
        if value == "":
            return Text('""', style="dim")
        if value.lstrip()[:1] in {"{", "["}:
            try:
                parsed = json.loads(value)
            except ValueError:
                pass
            else:
                return Text(json.dumps(parsed, indent=2, ensure_ascii=False))
        return Text(value)
    return Text(str(value))


class RowDetailScreen(ModalScreen[int]):
    """Show one result row as a vertical "field: value" sheet."""

    CSS = """
    RowDetailScreen { align: center middle; background: $background 70%; }
    #detail { width: 90%; height: 90%; padding: 0 1; border: round $accent; background: $surface; }
    #detail-title { height: 1; color: $accent; text-style: bold; }
    #detail-filter { margin: 1 0 0 0; }
    #detail-fields { height: 1fr; padding: 1 0; }
    #detail-help { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "close", "Fechar"),
        # Priority so the arrows change rows even while typing in the filter.
        Binding("up", "move(-1)", "Linha anterior", priority=True),
        Binding("down", "move(1)", "Próxima linha", priority=True),
        Binding("pageup", "scroll_fields(-1)", "Rolar", show=False),
        Binding("pagedown", "scroll_fields(1)", "Rolar", show=False),
    ]

    def __init__(self, columns: list[str], rows: list[tuple[Any, ...]], row_index: int) -> None:
        super().__init__()
        self._columns = columns
        self._rows = rows
        self.row_index = row_index

    def compose(self) -> ComposeResult:
        with Vertical(id="detail"):
            yield Static(id="detail-title")
            yield Input(placeholder="Filtrar campos (ex.: tel)", id="detail-filter")
            with VerticalScroll(id="detail-fields"):
                yield Static(id="detail-body")
            yield Static(
                "↑/↓ linha anterior/próxima  •  PgUp/PgDn rolar  •  Ctrl+E exportar a linha em JSON  •  Esc fechar",
                id="detail-help",
            )

    def on_mount(self) -> None:
        self.refresh_fields()
        self.query_one("#detail-filter", Input).focus()

    def current_row(self) -> tuple[list[str], tuple[Any, ...]]:
        """Columns and values of the row being shown (for Ctrl+E)."""
        return self._columns, self._rows[self.row_index]

    def visible_fields(self) -> list[tuple[str, Any]]:
        term = self.query_one("#detail-filter", Input).value.strip().casefold()
        row = self._rows[self.row_index]
        return [(name, value) for name, value in zip(self._columns, row) if term in name.casefold()]

    def refresh_fields(self) -> None:
        fields = self.visible_fields()
        title = f"Linha {self.row_index + 1} de {len(self._rows)}"
        if len(fields) != len(self._columns):
            title += f"  •  {len(fields)} de {len(self._columns)} campos"
        self.query_one("#detail-title", Static).update(title)

        body = self.query_one("#detail-body", Static)
        if not fields:
            body.update(Text("Nenhum campo corresponde ao filtro.", style="dim"))
            return
        grid = Table.grid(padding=(0, 2), expand=True)
        grid.add_column(justify="right", style="bold cyan", no_wrap=True)
        grid.add_column(ratio=1, overflow="fold")
        for name, value in fields:
            grid.add_row(name, format_detail_value(value))
        body.update(grid)

    @on(Input.Changed, "#detail-filter")
    def _filter_changed(self) -> None:
        self.refresh_fields()

    def action_move(self, step: int) -> None:
        target = self.row_index + step
        if 0 <= target < len(self._rows):
            self.row_index = target
            self.refresh_fields()
            self.query_one("#detail-fields", VerticalScroll).scroll_home(animate=False)

    def action_scroll_fields(self, direction: int) -> None:
        fields = self.query_one("#detail-fields", VerticalScroll)
        if direction < 0:
            fields.scroll_page_up()
        else:
            fields.scroll_page_down()

    def action_close(self) -> None:
        # First Esc clears the filter, the next one closes the sheet.
        search = self.query_one("#detail-filter", Input)
        if search.value:
            search.value = ""
        else:
            self.dismiss(self.row_index)
