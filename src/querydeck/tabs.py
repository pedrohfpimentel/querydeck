from __future__ import annotations

from decimal import Decimal
from typing import Any

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import DataTable, RichLog, TabPane, TextArea

from querydeck.database import QueryResult, Transaction
from querydeck.row_detail import RowDetailScreen

ROW_BATCH = 2000
"""Rows added to the result table per screen refresh."""

CELL_MAX_CHARS = 60
"""Longer values are cut in the grid (with "…"); the row sheet shows them whole."""

WELCOME_SQL = """-- Escreva sua consulta e pressione F5 (ou Ctrl+J)
SELECT 1 AS pronto;
"""


class ResultTable(DataTable):
    """Result grid where Enter or a double click opens the row sheet."""

    BINDINGS = [Binding("enter", "open_row", "Ver linha", show=False)]

    class RowOpened(Message):
        def __init__(self, row_index: int) -> None:
            super().__init__()
            self.row_index = row_index

    def action_open_row(self) -> None:
        if self.row_count:
            self.post_message(self.RowOpened(self.cursor_row))

    def scroll_to_column(self, index: int) -> None:
        """Scroll sideways so the column becomes the first one visible.

        The row cursor never scrolls sideways by itself, so the offset is the
        sum of the widths of the columns to the left.
        """
        x = sum(column.get_render_width(self) for column in self.ordered_columns[:index])
        self.scroll_to(x=x, animate=False)

    def on_click(self, event: events.Click) -> None:
        # The first click of a double click already moved the cursor to the row;
        # wait for DataTable's own click handling before reading it.
        if event.chain >= 2 and event.style.meta.get("row", -1) >= 0:
            self.call_after_refresh(self.action_open_row)


def render_cell(value: Any) -> Text:
    if value is None:
        return Text("NULL", style="italic dim")
    if isinstance(value, bool):
        return Text(str(value).lower(), style="cyan")
    if isinstance(value, (int, float, Decimal)):
        return Text(str(value), style="bright_cyan", justify="right")
    text = str(value).replace("\n", " ↵ ")
    if len(text) > CELL_MAX_CHARS:
        # Keep the grid narrow; the row sheet (Enter) shows the full value.
        return Text.assemble(text[: CELL_MAX_CHARS - 1], ("…", "dim"))
    return Text(text)


class QueryTab(TabPane):
    """One query tab: its own editor, result table and status line."""

    class StatusChanged(Message):
        pass

    def __init__(self, number: int, sql: str = WELCOME_SQL) -> None:
        super().__init__(f"Consulta {number}", id=f"query-tab-{number}")
        self._initial_sql = sql
        self.status_text = ""
        self.last_result: QueryResult | None = None
        # With --allow-write: the uncommitted transaction of this tab (writes.py).
        self.transaction: Transaction | None = None
        # True while a command runs; the transaction's connection takes one at a time.
        self.busy = False
        # Bumped when a query starts: a slower, older query must not overwrite a newer one.
        self.query_generation = 0
        # Bumped when a result or error is shown, so batches of an older result stop.
        self._render_generation = 0

    def compose(self) -> ComposeResult:
        with Vertical(classes="editor-wrap"):
            yield TextArea(self._initial_sql, language="sql", show_line_numbers=True, classes="query-editor")
        with Vertical(classes="results"):
            yield ResultTable(zebra_stripes=True, cursor_type="row", classes="result-table")
            yield RichLog(highlight=True, markup=True, classes="messages")

    @property
    def editor(self) -> TextArea:
        return self.query_one(TextArea)

    @property
    def table(self) -> ResultTable:
        return self.query_one(ResultTable)

    @property
    def messages(self) -> RichLog:
        return self.query_one(RichLog)

    def set_status(self, message: str) -> None:
        self.status_text = message
        self.post_message(self.StatusChanged())

    def show_result(self, result: QueryResult, *, allow_write: bool, pending: bool = False) -> None:
        self._render_generation += 1
        self.last_result = result
        table, messages = self.table, self.messages
        if not result.columns:
            # UPDATE, DELETE, DDL…: there is no table to show, only what changed.
            changed = "" if result.affected is None else f"{result.affected} linha(s) afetada(s)"
            if pending:
                outcome = (
                    "[bold yellow]Comando executado, mas ainda NÃO gravado.[/bold yellow] "
                    "Confira com SELECT nesta aba; F8 para COMMIT ou ROLLBACK."
                )
            elif allow_write:
                outcome = "[bold green]Comando executado e gravado.[/bold green]"
            else:
                outcome = "[bold yellow]Comando executado, mas nada foi gravado (modo somente leitura).[/bold yellow]"
            table.display = False
            messages.display = True
            messages.clear()
            messages.write(f"{outcome} {changed}".rstrip())
            self.set_status(" • ".join(part for part in ("Comando executado", changed, f"{result.elapsed_ms:.1f} ms") if part))
            return
        messages.display = False
        table.display = True
        table.clear(columns=True)
        table.add_columns(*result.columns)
        table.focus()
        self._add_rows_in_batches(result, 0, self._render_generation)

    def _add_rows_in_batches(self, result: QueryResult, start: int, generation: int) -> None:
        """Fill the table a slice at a time, so a big result never freezes the screen."""
        if generation != self._render_generation:
            return  # a newer query (or an error) replaced this result
        end = min(start + ROW_BATCH, len(result.rows))
        self.table.add_rows([render_cell(value) for value in row] for row in result.rows[start:end])
        total = len(result.rows)
        if end < total:
            self.set_status(f"Exibindo {end} de {total} linhas…")
            self.call_after_refresh(self._add_rows_in_batches, result, end, generation)
            return
        suffix = f" (limite de {total} atingido)" if result.truncated else ""
        self.set_status(f"{total} linhas • {result.elapsed_ms:.1f} ms{suffix}")

    def show_error(self, message: str) -> None:
        self._render_generation += 1
        # The previous result is no longer on screen: don't export or jump into it.
        self.last_result = None
        self.table.display = False
        messages = self.messages
        messages.display = True
        messages.clear()
        messages.write(f"[bold red]Ops.[/bold red] {message}")
        self.set_status("Não foi possível concluir")

    @on(ResultTable.RowOpened)
    def _open_row_detail(self, event: ResultTable.RowOpened) -> None:
        event.stop()
        result = self.last_result
        if not result or not result.rows:
            return
        self.app.push_screen(RowDetailScreen(result.columns, result.rows, event.row_index), self._row_detail_closed)

    def _row_detail_closed(self, row_index: int | None) -> None:
        # Leave the table cursor on the last row viewed in the sheet.
        if row_index is not None:
            self.table.move_cursor(row=row_index)
