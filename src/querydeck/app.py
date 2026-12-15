from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Label, Static, TabbedContent, Tree
from textual.widgets.tree import TreeNode

from querydeck.catalog import CatalogTree, TableDetailScreen, TableRef, column_label
from querydeck.database import ColumnInfo, Database, QueryResult
from querydeck.history import HistoryEntry, HistoryScreen, QueryHistory
from querydeck.security import validate_read_only
from querydeck.tabs import QueryTab


class ConnectionScreen(ModalScreen[str | None]):
    CSS = """
    ConnectionScreen { align: center middle; background: $background 70%; }
    #dialog { width: 76; height: auto; padding: 1 2; border: round $accent; background: $surface; }
    #dialog Label { margin-bottom: 1; }
    #connection-url { margin-bottom: 1; }
    #buttons { height: auto; align-horizontal: right; }
    #buttons Button { margin-left: 1; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Conectar a um banco")
            yield Input(placeholder="mysql://usuário:senha@servidor/banco", id="connection-url")
            yield Static("SQLite, PostgreSQL e MySQL/MariaDB • somente leitura por padrão", classes="hint")
            with Horizontal(id="buttons"):
                yield Button("Cancelar", id="cancel")
                yield Button("Conectar", id="connect", variant="primary")

    @on(Button.Pressed, "#connect")
    def connect(self) -> None:
        value = self.query_one("#connection-url", Input).value.strip()
        if value:
            self.dismiss(value)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)

    @on(Input.Submitted)
    def submit(self) -> None:
        self.connect()


class QueryDeckApp(App[None]):
    TITLE = "QueryDeck"
    SUB_TITLE = "SQL no terminal, sem sofrimento"
    CSS = """
    Screen { layout: vertical; }
    #workspace { height: 1fr; }
    #catalog-panel { width: 34; min-width: 20; border-right: solid $primary-darken-2; }
    #catalog-title { height: 3; padding: 1; color: $text-muted; }
    #catalog { height: 1fr; padding: 0 1; }
    #main { width: 1fr; }
    #tabs { height: 1fr; }
    #tabs > ContentSwitcher { height: 1fr; }
    QueryTab { height: 1fr; padding: 0; }
    .editor-wrap { height: 42%; min-height: 8; border-bottom: solid $primary-darken-2; }
    .query-editor { height: 1fr; border: none; }
    .results { height: 1fr; }
    .result-table { height: 1fr; }
    .messages { height: 1fr; display: none; padding: 1 2; }
    #status { height: 1; padding: 0 1; background: $boost; color: $text-muted; }
    .hint { color: $text-muted; }
    """
    BINDINGS = [
        # Most terminals send Ctrl+Enter as a plain Enter, so F5/Ctrl+J are the
        # shortcuts that work everywhere (including over SSH).
        Binding("f5,ctrl+j,ctrl+enter", "run_query", "Executar", priority=True),
        # Priority so they also work inside the editor (where Ctrl+W would delete
        # a word). Ctrl+PageUp/PageDown are taken by GNOME Terminal's own tabs.
        Binding("ctrl+t", "new_tab", "Nova aba", priority=True),
        Binding("ctrl+w", "close_tab", "Fechar aba", priority=True),
        Binding("alt+right", "switch_tab(1)", "Próxima aba", show=False, priority=True),
        Binding("alt+left", "switch_tab(-1)", "Aba anterior", show=False, priority=True),
        ("ctrl+r", "show_history", "Histórico"),
        ("ctrl+l", "focus_editor", "Editor"),
        ("ctrl+b", "toggle_catalog", "Catálogo"),
        ("ctrl+q", "quit", "Sair"),
    ]

    def __init__(
        self,
        url: str | None,
        *,
        allow_write: bool = False,
        row_limit: int | None = None,
        history: QueryHistory | None = None,
    ) -> None:
        super().__init__()
        self.initial_url = url
        self.allow_write = allow_write
        self.row_limit = row_limit
        self.history = history or QueryHistory()
        self.database: Database | None = None
        self.connection_status = "Desconectado"
        self._tab_counter = 1

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="workspace"):
            with Vertical(id="catalog-panel"):
                yield Static("CATÁLOGO", id="catalog-title")
                yield CatalogTree("banco", id="catalog")
            with Vertical(id="main"):
                with TabbedContent(id="tabs"):
                    yield QueryTab(1)
        yield Static(self.connection_status, id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.active_tab.editor.focus()
        if self.initial_url:
            self.connect_database(self.initial_url)
        else:
            self.push_screen(ConnectionScreen(), self._connection_chosen)

    # --- tabs -----------------------------------------------------------------

    @property
    def active_tab(self) -> QueryTab:
        return self.query_one("#tabs", TabbedContent).active_pane  # type: ignore[return-value]

    def _tabs_blocked(self) -> bool:
        # Priority bindings also fire over dialogs (row sheet, history…).
        return isinstance(self.screen, ModalScreen)

    async def action_new_tab(self) -> None:
        if self._tabs_blocked():
            return
        self._tab_counter += 1
        tab = QueryTab(self._tab_counter)
        tabs = self.query_one("#tabs", TabbedContent)
        await tabs.add_pane(tab)
        tabs.active = tab.id
        self.call_after_refresh(tab.editor.focus)

    def action_close_tab(self) -> None:
        if self._tabs_blocked():
            return
        if len(self.query(QueryTab)) <= 1:
            self.notify("A última aba não pode ser fechada.", severity="warning")
            return
        self.query_one("#tabs", TabbedContent).remove_pane(self.active_tab.id)

    def action_switch_tab(self, step: int) -> None:
        if self._tabs_blocked():
            return
        panes = list(self.query(QueryTab))
        index = panes.index(self.active_tab)
        self.query_one("#tabs", TabbedContent).active = panes[(index + step) % len(panes)].id

    @on(TabbedContent.TabActivated, "#tabs")
    def _tab_activated(self, event: TabbedContent.TabActivated) -> None:
        self.refresh_status()
        if isinstance(event.pane, QueryTab):
            self.call_after_refresh(event.pane.editor.focus)

    @on(QueryTab.StatusChanged)
    def _tab_status_changed(self) -> None:
        self.refresh_status()

    def refresh_status(self) -> None:
        # active_pane is briefly None while the tabs are being mounted.
        tab_status = getattr(self.query_one("#tabs", TabbedContent).active_pane, "status_text", "")
        text = f"{self.connection_status}  │  {tab_status}" if tab_status else self.connection_status
        self.query_one("#status", Static).update(text)

    def _set_connection_status(self, message: str) -> None:
        self.connection_status = message
        self.refresh_status()

    # --- connection -----------------------------------------------------------

    def _connection_chosen(self, url: str | None) -> None:
        if url:
            self.connect_database(url)

    @work(thread=True, exclusive=True, group="connection")
    def connect_database(self, url: str) -> None:
        self.call_from_thread(self._set_connection_status, "Conectando…")
        candidate: Database | None = None
        try:
            candidate = Database(url, row_limit=self.row_limit, allow_write=self.allow_write)
            candidate.test()
            catalog = candidate.catalog()
        except Exception as error:
            if candidate:
                candidate.dispose()
            self.call_from_thread(self._set_connection_status, "Desconectado")
            message = f"Falha na conexão: {error}"
            # Look the tab up on the UI thread, not from this worker thread.
            self.call_from_thread(lambda: self.active_tab.show_error(message))
            return
        if self.database:
            self.database.dispose()
        self.database = candidate
        self.call_from_thread(self._populate_catalog, catalog)
        mode = "escrita liberada" if self.allow_write else "somente leitura"
        self.call_from_thread(self._set_connection_status, f"{candidate.safe_label}  •  {mode}")

    # --- queries --------------------------------------------------------------

    def action_run_query(self) -> None:
        if self._tabs_blocked():
            return
        tab = self.active_tab
        if not self.database:
            tab.show_error("Conecte a um banco antes de executar a consulta.")
            return
        sql = tab.editor.selected_text.strip() or tab.editor.text.strip()
        if not self.allow_write:
            valid, message = validate_read_only(sql)
            if not valid:
                tab.show_error(message)
                return
        tab.query_generation += 1
        tab.set_status("Executando consulta…")
        self._execute_query(tab, sql, tab.query_generation)

    @work(thread=True, group="query")
    def _execute_query(self, tab: QueryTab, sql: str, generation: int) -> None:
        # Not exclusive: each tab may have its own query running at the same time.
        assert self.database is not None
        label = self.database.short_label
        try:
            result = self.database.execute(sql)
        except Exception as error:
            self._remember(HistoryEntry(sql, label, error=str(error)))
            self.call_from_thread(self._deliver_error, tab, generation, f"Erro na consulta: {error}")
            return
        rows = len(result.rows) if result.columns else None
        self._remember(HistoryEntry(sql, label, rows=rows, elapsed_ms=round(result.elapsed_ms, 1)))
        self.call_from_thread(self._deliver_result, tab, generation, result)

    def _tab_still_wants(self, tab: QueryTab, generation: int) -> bool:
        # The tab may have been closed, or a newer query started there meanwhile.
        return generation == tab.query_generation and tab in self.query(QueryTab)

    def _deliver_result(self, tab: QueryTab, generation: int, result: QueryResult) -> None:
        if self._tab_still_wants(tab, generation):
            tab.show_result(result, allow_write=self.allow_write)

    def _deliver_error(self, tab: QueryTab, generation: int, message: str) -> None:
        if self._tab_still_wants(tab, generation):
            tab.show_error(message)

    # --- history --------------------------------------------------------------

    def _remember(self, entry: HistoryEntry) -> None:
        try:
            self.history.add(entry)
        except OSError as error:
            # Failing to save history must not hide the query result.
            self.call_from_thread(self.notify, f"Não foi possível salvar o histórico: {error}", severity="warning")

    def action_show_history(self) -> None:
        if self._tabs_blocked():
            return
        self.push_screen(HistoryScreen(self.history.load()), self._history_chosen)

    def _history_chosen(self, sql: str | None) -> None:
        if not sql:
            return
        editor = self.active_tab.editor
        # replace() instead of assigning .text keeps it undoable with Ctrl+Z.
        editor.replace(sql, (0, 0), editor.document.end)
        editor.focus()

    # --- catalog --------------------------------------------------------------

    def _populate_catalog(self, catalog: list[tuple[str, list[tuple[str, str]]]]) -> None:
        tree = self.query_one("#catalog", Tree)
        tree.clear()
        tree.root.set_label("banco")
        for schema, objects in catalog:
            schema_node = tree.root.add(schema, expand=True)
            for name, kind in objects:
                icon = "◇" if kind == "view" else "▦"
                schema_node.add(f"{icon} {name}", data=TableRef(schema, name, kind), allow_expand=True)
        tree.root.expand()

    @on(Tree.NodeExpanded, "#catalog")
    def _table_expanded(self, event: Tree.NodeExpanded) -> None:
        table = event.node.data
        if isinstance(table, TableRef) and table.columns is None and not event.node.children:
            event.node.add_leaf(Text("carregando…", style="dim italic"))
            self._load_columns(event.node, open_detail=False)

    @on(CatalogTree.TableOpened)
    def _table_opened(self, event: CatalogTree.TableOpened) -> None:
        table = event.node.data
        if table.columns is None:
            self._load_columns(event.node, open_detail=True)
        else:
            self.push_screen(TableDetailScreen(table))

    @work(thread=True, group="columns")
    def _load_columns(self, node: TreeNode, open_detail: bool) -> None:
        table: TableRef = node.data
        if self.database is None:
            return
        try:
            columns = self.database.describe_table(table.schema, table.name)
        except Exception as error:
            self.call_from_thread(
                self.notify, f"Não foi possível ler as colunas de {table.name}: {error}", severity="error"
            )
            return
        self.call_from_thread(self._show_columns, node, columns, open_detail)

    def _show_columns(self, node: TreeNode, columns: list[ColumnInfo], open_detail: bool) -> None:
        table: TableRef = node.data
        table.columns = columns
        node.remove_children()
        for column in columns:
            node.add_leaf(column_label(column), data=column)
        if open_detail:
            self.push_screen(TableDetailScreen(table))

    # --- misc -----------------------------------------------------------------

    def action_focus_editor(self) -> None:
        self.active_tab.editor.focus()

    def action_toggle_catalog(self) -> None:
        panel = self.query_one("#catalog-panel")
        panel.display = not panel.display

    def on_unmount(self) -> None:
        if self.database:
            self.database.dispose()
