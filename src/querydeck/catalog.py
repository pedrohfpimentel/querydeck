from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Static, Tree
from textual.widgets.tree import TreeNode

from querydeck.database import ColumnInfo


@dataclass
class TableRef:
    schema: str | None
    name: str
    kind: str
    columns: list[ColumnInfo] | None = None
    """Filled lazily, the first time the table is expanded or opened."""


def column_label(column: ColumnInfo) -> Text:
    label = Text(column.name, style="bold" if column.primary_key else "")
    label.append(f"  {column.type.lower()}", style="dim")
    if column.key:
        label.append(f"  {column.key}", style="yellow")
    return label


class CatalogFilter(Input):
    """Filter box above the catalog: typing narrows the tables, Esc clears it."""

    BINDINGS = [Binding("escape", "clear", "Limpar filtro", show=False)]

    def action_clear(self) -> None:
        self.value = ""


class CatalogTree(Tree):
    """Catalog where a click expands a table and Enter/double click opens its columns."""

    BINDINGS = [Binding("enter", "open_node", "Ver colunas", show=False)]

    class TableOpened(Message):
        def __init__(self, node: TreeNode) -> None:
            super().__init__()
            self.node = node

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # Expanding is handled in on_click, so a double click can tell itself
        # apart from two single clicks.
        self.auto_expand = False

    @staticmethod
    def _table_node(node: TreeNode | None) -> TreeNode | None:
        if node is None:
            return None
        if isinstance(node.data, TableRef):
            return node
        if isinstance(node.data, ColumnInfo):
            return node.parent
        return None

    def action_open_node(self) -> None:
        node = self.cursor_node
        table_node = self._table_node(node)
        if table_node is not None:
            self.post_message(self.TableOpened(table_node))
        elif node is not None and node.allow_expand:
            node.toggle()

    def on_click(self, event: events.Click) -> None:
        meta = event.style.meta
        # Clicks on the ▶ arrow are already handled by Tree itself.
        if "line" not in meta or meta.get("toggle"):
            return
        node = self.get_node_at_line(meta["line"])
        if node is None:
            return
        if node.allow_expand:
            node.toggle()
        if event.chain >= 2:
            table_node = self._table_node(node)
            if table_node is not None:
                if node.allow_expand:
                    node.toggle()  # undo the expand/collapse of the second click
                self.post_message(self.TableOpened(table_node))


class TableDetailScreen(ModalScreen[None]):
    """List a table's columns with type, nullability, keys, default and comment."""

    CSS = """
    TableDetailScreen { align: center middle; background: $background 70%; }
    #table-detail { width: 90%; height: 90%; padding: 0 1; border: round $accent; background: $surface; }
    #table-detail-title { height: 1; color: $accent; text-style: bold; }
    #table-detail-filter { margin: 1 0; }
    #table-detail-columns { height: 1fr; }
    #table-detail-help { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "close", "Fechar"),
        # Priority so the arrows move through the columns while typing in the filter.
        Binding("up", "cursor(-1)", "Anterior", priority=True),
        Binding("down", "cursor(1)", "Próxima", priority=True),
    ]

    def __init__(self, table: TableRef) -> None:
        super().__init__()
        self.table = table

    def compose(self) -> ComposeResult:
        with Vertical(id="table-detail"):
            yield Static(id="table-detail-title")
            yield Input(placeholder="Filtrar colunas por nome ou comentário (ex.: tel)", id="table-detail-filter")
            yield DataTable(id="table-detail-columns", zebra_stripes=True, cursor_type="row")
            yield Static("↑/↓ navegar  •  digite para filtrar  •  Esc fechar", id="table-detail-help")

    def on_mount(self) -> None:
        self.query_one("#table-detail-columns", DataTable).add_columns(
            "#", "Coluna", "Tipo", "Nulo", "Chave", "Padrão", "Referência", "Comentário"
        )
        self.refresh_columns()
        self.query_one("#table-detail-filter", Input).focus()

    def visible_columns(self) -> list[ColumnInfo]:
        term = self.query_one("#table-detail-filter", Input).value.strip().casefold()
        return [
            column
            for column in self.table.columns or []
            if term in column.name.casefold() or term in (column.comment or "").casefold()
        ]

    def refresh_columns(self) -> None:
        all_columns = self.table.columns or []
        visible = self.visible_columns()
        kind = "View" if self.table.kind == "view" else "Tabela"
        name = f"{self.table.schema}.{self.table.name}" if self.table.schema else self.table.name
        title = f"{kind} {name}  •  {len(all_columns)} colunas"
        if len(visible) != len(all_columns):
            title += f"  •  {len(visible)} no filtro"
        self.query_one("#table-detail-title", Static).update(title)

        grid = self.query_one("#table-detail-columns", DataTable)
        grid.clear()
        for column in visible:
            grid.add_row(
                Text(str(all_columns.index(column) + 1), style="dim", justify="right"),
                Text(column.name, style="bold" if column.primary_key else ""),
                Text(column.type.lower(), style="cyan"),
                Text("sim" if column.nullable else "não", style="dim" if column.nullable else ""),
                Text(column.key, style="yellow"),
                Text(column.default or ""),
                Text(column.references or ""),
                Text((column.comment or "").replace("\n", " ")),
            )

    @on(Input.Changed, "#table-detail-filter")
    def _filter_changed(self) -> None:
        self.refresh_columns()

    def action_cursor(self, step: int) -> None:
        grid = self.query_one("#table-detail-columns", DataTable)
        if step < 0:
            grid.action_cursor_up()
        else:
            grid.action_cursor_down()

    def action_close(self) -> None:
        # First Esc clears the filter, the next one closes the window.
        search = self.query_one("#table-detail-filter", Input)
        if search.value:
            search.value = ""
        else:
            self.dismiss()
