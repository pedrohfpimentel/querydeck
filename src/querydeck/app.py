from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Header, Static, TabbedContent, Tree
from textual.widgets.tree import TreeNode

from querydeck.catalog import CatalogFilter, CatalogTree, TableDetailScreen, TableRef, column_label
from querydeck.database import ColumnHit, ColumnInfo, Database, QueryResult, Transaction
from querydeck.export import TABLE_CHOICES, ExportScreen, export_directory, write_export
from querydeck.finder import ColumnJumpScreen, ColumnSearchScreen
from querydeck.help import HelpScreen
from querydeck.history import HistoryEntry, HistoryScreen, QueryHistory
from querydeck.row_detail import RowDetailScreen
from querydeck.security import validate_read_only
from querydeck.tabs import QueryTab
from querydeck.writes import PREVIEW_ROWS, TransactionScreen, WritePlan, WritePreviewScreen, analyze_write


class QueryDeckApp(App[None]):
    """The interface. The connection details are gathered before, in cli.py."""

    TITLE = "QueryDeck"
    SUB_TITLE = "SQL no terminal, sem sofrimento"
    CSS = """
    Screen { layout: vertical; }
    #workspace { height: 1fr; }
    #catalog-panel { width: 34; min-width: 20; border-right: solid $primary-darken-2; }
    #catalog-title { height: 1; margin-top: 1; padding: 0 1; color: $text-muted; }
    #catalog-filter { margin: 0 1; }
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
    """
    # Textual's command palette (Ctrl+P) is in English and has little to offer
    # here; the "Ver comandos" window (F1/Ctrl+O) lists everything instead.
    ENABLE_COMMAND_PALETTE = False

    # The footer shows only Executar, Exportar, Ver comandos and Sair; the rest
    # (show=False) is listed in the "Ver comandos" window (help.py).
    BINDINGS = [
        # Most terminals send Ctrl+Enter as a plain Enter, so F5/Ctrl+J are the
        # shortcuts that work everywhere (including over SSH).
        Binding("f5,ctrl+j,ctrl+enter", "run_query", "Executar", priority=True),
        # Shown only while the current tab has an uncommitted change (check_action).
        Binding("f8", "transaction", "COMMIT/ROLLBACK", priority=True),
        # Priority: in the editor Ctrl+E would go to the end of the line (End still does).
        Binding("ctrl+e", "export", "Exportar", priority=True),
        # GNOME Terminal takes F1 for its own help, hence Ctrl+O too.
        Binding("f1,ctrl+o", "show_help", "Ver comandos", key_display="F1/^O", priority=True),
        Binding("ctrl+q", "quit", "Sair"),
        # Priority so they also work inside the editor (where Ctrl+W would delete
        # a word). Ctrl+PageUp/PageDown are taken by GNOME Terminal's own tabs.
        Binding("ctrl+t", "new_tab", "Nova aba", show=False, priority=True),
        Binding("ctrl+w", "close_tab", "Fechar aba", show=False, priority=True),
        Binding("alt+right", "switch_tab(1)", "Próxima aba", show=False, priority=True),
        Binding("alt+left", "switch_tab(-1)", "Aba anterior", show=False, priority=True),
        # Priority: inside the editor Ctrl+F would delete the next word.
        Binding("ctrl+f", "search_columns", "Buscar coluna", show=False, priority=True),
        Binding("ctrl+g", "jump_column", "Ir p/ coluna", show=False, priority=True),
        Binding("ctrl+r", "show_history", "Histórico", show=False),
        Binding("ctrl+l", "focus_editor", "Editor", show=False),
        Binding("ctrl+b", "toggle_catalog", "Catálogo", show=False),
    ]

    def __init__(
        self,
        url: str,
        *,
        allow_write: bool = False,
        row_limit: int | None = None,
        history: QueryHistory | None = None,
        export_dir: str | None = None,
    ) -> None:
        super().__init__()
        self.initial_url = url
        self.allow_write = allow_write
        self.row_limit = row_limit
        self.history = history or QueryHistory()
        self.export_dir = export_directory(export_dir)
        self.database: Database | None = None
        self.connection_status = "Desconectado"
        self._tab_counter = 1
        # Tables of the connected database; the tree is rebuilt from it when filtering.
        self._catalog: list[tuple[str, list[TableRef]]] = []
        # Every column of the database, read on the first Ctrl+F and kept in memory.
        self._column_index: list[ColumnHit] | None = None
        # Column to put the catalog cursor on once its table's columns are loaded.
        self._pending_column: tuple[TableRef, str] | None = None
        # Uncommitted transactions of every tab, rolled back when the app closes.
        self._open_transactions: set[Transaction] = set()
        # Kept as references: with a window open (preview, history…) the app's
        # query_one() searches only that window and would not find them.
        self._tabs = TabbedContent(id="tabs")
        self._status = Static(self.connection_status, id="status")

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="workspace"):
            with Vertical(id="catalog-panel"):
                yield Static("CATÁLOGO", id="catalog-title")
                yield CatalogFilter(placeholder="Filtrar tabelas", id="catalog-filter")
                yield CatalogTree("banco", id="catalog")
            with Vertical(id="main"):
                with self._tabs:
                    yield QueryTab(1)
        yield self._status
        yield Footer()

    def on_mount(self) -> None:
        self.active_tab.editor.focus()
        self.connect_database(self.initial_url)

    # --- tabs -----------------------------------------------------------------

    @property
    def active_tab(self) -> QueryTab:
        return self._tabs.active_pane  # type: ignore[return-value]

    def _tabs_blocked(self) -> bool:
        # Priority bindings also fire over dialogs (row sheet, history…).
        return isinstance(self.screen, ModalScreen)

    async def action_new_tab(self) -> None:
        if self._tabs_blocked():
            return
        self._tab_counter += 1
        tab = QueryTab(self._tab_counter)
        tabs = self._tabs
        await tabs.add_pane(tab)
        tabs.active = tab.id
        self.call_after_refresh(tab.editor.focus)

    def action_close_tab(self) -> None:
        if self._tabs_blocked():
            return
        if len(self._tabs.query(QueryTab)) <= 1:
            self.notify("A última aba não pode ser fechada.", severity="warning")
            return
        tab = self.active_tab
        if tab.transaction is not None:
            # Closing without deciding undoes the pending changes.
            transaction, tab.transaction = tab.transaction, None
            self._end_transaction(tab, transaction, commit=False, closing=True)
        self._tabs.remove_pane(tab.id)

    def action_switch_tab(self, step: int) -> None:
        if self._tabs_blocked():
            return
        panes = list(self._tabs.query(QueryTab))
        index = panes.index(self.active_tab)
        self._tabs.active = panes[(index + step) % len(panes)].id

    @on(TabbedContent.TabActivated, "#tabs")
    def _tab_activated(self, event: TabbedContent.TabActivated) -> None:
        self.refresh_status()
        self.refresh_bindings()
        if isinstance(event.pane, QueryTab):
            self.call_after_refresh(event.pane.editor.focus)

    @on(QueryTab.StatusChanged)
    def _tab_status_changed(self) -> None:
        self.refresh_status()

    def refresh_status(self) -> None:
        # active_pane is briefly None while the tabs are being mounted.
        pane = self._tabs.active_pane
        tab_status = getattr(pane, "status_text", "")
        text = Text(f"{self.connection_status}  │  {tab_status}" if tab_status else self.connection_status)
        transaction = getattr(pane, "transaction", None)
        if transaction is not None:
            text.append("  │  ")
            text.append(
                f" TRANSAÇÃO ABERTA: {len(transaction.statements)} comando(s), "
                f"{transaction.affected} linha(s) • F8 COMMIT/ROLLBACK ",
                style="bold black on yellow",
            )
        self._status.update(text)

    def _set_connection_status(self, message: str) -> None:
        self.connection_status = message
        self.refresh_status()

    # --- connection -----------------------------------------------------------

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
        self._column_index = None
        self.call_from_thread(self._populate_catalog, catalog)
        if self.allow_write:
            mode = "escrita liberada"
        elif candidate.server_read_only:
            mode = "somente leitura"
        else:
            # The server refused its read-only mode: only the filter and the rollback protect.
            mode = "somente leitura (sem proteção do servidor)"
        self.call_from_thread(self._set_connection_status, f"{candidate.safe_label}  •  {mode}")

    # --- queries --------------------------------------------------------------

    def action_run_query(self) -> None:
        if self._tabs_blocked():
            return
        tab = self.active_tab
        if not self.database:
            tab.show_error("Conecte a um banco antes de executar a consulta.")
            return
        if tab.busy and tab.transaction is not None:
            self.notify("Aguarde: o comando anterior desta aba ainda está rodando.", severity="warning")
            return
        sql = tab.editor.selected_text.strip() or tab.editor.text.strip()
        if not self.allow_write:
            valid, message = validate_read_only(sql)
            if not valid:
                tab.show_error(message)
                return
        else:
            try:
                plan = analyze_write(sql, self.database.url.get_backend_name())
            except ValueError as error:
                tab.show_error(str(error))
                return
            if plan is not None:
                # A writing command: show what it will change before running it.
                tab.query_generation += 1
                tab.busy = True
                tab.set_status("Montando a prévia da alteração…")
                self._prepare_write(tab, sql, plan, tab.query_generation)
                return
        tab.query_generation += 1
        tab.busy = True
        tab.set_status("Executando consulta…")
        self._execute_query(tab, sql, tab.query_generation)

    @work(thread=True, group="query")
    def _execute_query(self, tab: QueryTab, sql: str, generation: int) -> None:
        # Not exclusive: each tab may have its own query running at the same time.
        assert self.database is not None
        label = self.database.short_label
        try:
            # With a pending transaction the SELECT sees the changes not saved yet.
            result = tab.transaction.run(sql) if tab.transaction else self.database.execute(sql)
        except Exception as error:
            self._remember(HistoryEntry(sql, label, error=str(error)))
            self.call_from_thread(self._deliver_error, tab, generation, f"Erro na consulta: {error}")
            return
        rows = len(result.rows) if result.columns else None
        self._remember(HistoryEntry(sql, label, rows=rows, elapsed_ms=round(result.elapsed_ms, 1)))
        self.call_from_thread(self._deliver_result, tab, generation, result)

    def _tab_still_wants(self, tab: QueryTab, generation: int) -> bool:
        # The tab may have been closed, or a newer query started there meanwhile.
        return generation == tab.query_generation and tab in self._tabs.query(QueryTab)

    def _deliver_result(self, tab: QueryTab, generation: int, result: QueryResult, pending: bool = False) -> None:
        tab.busy = False
        if self._tab_still_wants(tab, generation):
            tab.show_result(result, allow_write=self.allow_write, pending=pending)

    def _deliver_error(self, tab: QueryTab, generation: int, message: str) -> None:
        tab.busy = False
        if self._tab_still_wants(tab, generation):
            tab.show_error(message)

    # --- safer writes (only with --allow-write) ---------------------------------

    @work(thread=True, group="query")
    def _prepare_write(self, tab: QueryTab, sql: str, plan: WritePlan, generation: int) -> None:
        """Open the tab's transaction (if needed) and run the preview SELECTs in it."""
        assert self.database is not None
        transaction = tab.transaction
        if transaction is None:
            try:
                transaction = self.database.begin()
            except Exception as error:
                self.call_from_thread(self._deliver_error, tab, generation, f"Falha ao abrir a transação: {error}")
                return
        count: int | None = None
        preview: QueryResult | None = None
        error: str | None = None
        if plan.previewable:
            assert plan.count_sql and plan.preview_sql
            try:
                count, preview = transaction.preview(plan.count_sql, plan.preview_sql, PREVIEW_ROWS)
            except Exception as problem:
                error = str(getattr(problem, "orig", None) or problem)
        self.call_from_thread(self._show_write_preview, tab, sql, plan, transaction, generation, count, preview, error)

    def _show_write_preview(
        self,
        tab: QueryTab,
        sql: str,
        plan: WritePlan,
        transaction: Transaction,
        generation: int,
        count: int | None,
        preview: QueryResult | None,
        error: str | None,
    ) -> None:
        tab.busy = False
        if tab.transaction is None:
            tab.transaction = transaction
            self._open_transactions.add(transaction)
        if not self._tab_still_wants(tab, generation):
            self._discard_if_empty(tab)
            return
        tab.set_status("Aguardando confirmação…")
        assert self.database is not None
        screen = WritePreviewScreen(
            plan, count=count, preview=preview, error=error, backend=self.database.url.get_backend_name()
        )
        self.push_screen(screen, lambda confirmed: self._write_confirmed(tab, sql, plan, count, confirmed))

    def _write_confirmed(self, tab: QueryTab, sql: str, plan: WritePlan, count: int | None, confirmed: bool | None) -> None:
        if not confirmed:
            self._discard_if_empty(tab)
            tab.set_status("Alteração cancelada; nada foi executado")
            self.notify("Cancelado: o comando não foi executado.", timeout=3)
            return
        tab.query_generation += 1
        tab.busy = True
        tab.set_status("Executando a alteração (ainda sem gravar)…")
        self._execute_write(tab, sql, plan, count, tab.query_generation)

    @work(thread=True, group="query")
    def _execute_write(self, tab: QueryTab, sql: str, plan: WritePlan, expected: int | None, generation: int) -> None:
        assert self.database is not None and tab.transaction is not None
        transaction = tab.transaction
        label = self.database.short_label
        try:
            result = transaction.run(sql)
        except Exception as error:
            self._remember(HistoryEntry(sql, label, error=str(error)))
            self.call_from_thread(self._write_failed, tab, generation, f"Erro na alteração: {error}")
            return
        self._remember(HistoryEntry(sql, label, elapsed_ms=round(result.elapsed_ms, 1)))
        transaction.record(result)
        backend = self.database.url.get_backend_name()
        if plan.implicit_commit and backend in {"mysql", "mariadb"}:
            # The server already saved everything (implicit COMMIT): close it.
            try:
                transaction.commit()
            except Exception:
                pass
            self.call_from_thread(self._transaction_closed, tab, transaction, None)
            self.call_from_thread(self._deliver_result, tab, generation, result)
            return
        self.call_from_thread(self._write_done, tab, generation, result, plan, expected)

    def _write_failed(self, tab: QueryTab, generation: int, message: str) -> None:
        self._deliver_error(tab, generation, message)
        self._discard_if_empty(tab)

    def _write_done(self, tab: QueryTab, generation: int, result: QueryResult, plan: WritePlan, expected: int | None) -> None:
        self._deliver_result(tab, generation, result, pending=True)
        self.refresh_status()
        self.refresh_bindings()
        changed = "" if result.affected is None else f": {result.affected} linha(s) afetada(s)"
        headline = f"{plan.verb} executado{changed}."
        if expected is not None and result.affected is not None and expected != result.affected:
            headline += f"\n[bold red]Atenção: a prévia indicava {expected} linha(s).[/bold red]"
        self._ask_transaction(tab, headline)

    def _ask_transaction(self, tab: QueryTab, headline: str = "") -> None:
        transaction = tab.transaction
        if transaction is None:
            return
        self.push_screen(
            TransactionScreen(headline, list(transaction.statements), transaction.affected),
            lambda choice: self._transaction_chosen(tab, choice),
        )

    def _transaction_chosen(self, tab: QueryTab, choice: str | None) -> None:
        if choice is None:
            self.notify("Transação continua aberta: confira com SELECT nesta aba. F8 para COMMIT ou ROLLBACK.")
            return
        if tab.transaction is None:
            return
        tab.busy = True
        tab.set_status("Gravando (COMMIT)…" if choice == "commit" else "Desfazendo (ROLLBACK)…")
        self._end_transaction(tab, tab.transaction, commit=choice == "commit")

    @work(thread=True, group="transaction")
    def _end_transaction(self, tab: QueryTab, transaction: Transaction, *, commit: bool, closing: bool = False) -> None:
        statements, affected = len(transaction.statements), transaction.affected
        try:
            if commit:
                transaction.commit()
            else:
                transaction.rollback()
        except Exception as error:
            if not transaction.closed:
                try:
                    transaction.rollback()
                except Exception:
                    pass
            message = f"{'COMMIT' if commit else 'ROLLBACK'} falhou: {error}"
            self.call_from_thread(self._transaction_closed, tab, transaction, message)
            return
        if commit:
            message = f"Gravado (COMMIT): {statements} comando(s), {affected} linha(s)."
        elif closing:
            message = f"Aba fechada: {statements} comando(s) desfeito(s) (ROLLBACK)." if statements else None
        else:
            message = f"Desfeito (ROLLBACK): {statements} comando(s), {affected} linha(s)."
        self.call_from_thread(self._transaction_closed, tab, transaction, message, commit)

    def _transaction_closed(
        self, tab: QueryTab, transaction: Transaction, message: str | None, committed: bool = False
    ) -> None:
        self._open_transactions.discard(transaction)
        if tab.transaction is transaction:
            tab.transaction = None
            tab.busy = False
            if message and tab in self._tabs.query(QueryTab):
                tab.set_status(message)
                tab.messages.write(f"[bold {'green' if committed else 'yellow'}]{message}[/]")
        if message:
            self.notify(message, severity="error" if "falhou" in message else "information")
        self.refresh_status()
        self.refresh_bindings()

    def _discard_if_empty(self, tab: QueryTab) -> None:
        """Close a transaction opened only for a preview that was not run."""
        transaction = tab.transaction
        if transaction is not None and not transaction.statements:
            # Detached now, so a new command never runs on a connection being closed.
            tab.transaction = None
            self._end_transaction(tab, transaction, commit=False, closing=True)

    def action_transaction(self) -> None:
        if self._tabs_blocked():
            return
        tab = self.active_tab
        if tab.transaction is None:
            return
        if tab.busy:
            self.notify("Aguarde: o comando anterior desta aba ainda está rodando.", severity="warning")
            return
        self._ask_transaction(tab)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # F8 appears in the footer only while the current tab has a transaction open.
        if action == "transaction":
            try:
                pane = self._tabs.active_pane
            except Exception:
                return False
            return getattr(pane, "transaction", None) is not None
        return True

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
        self._catalog = [
            (schema, [TableRef(schema, name, kind) for name, kind in objects]) for schema, objects in catalog
        ]
        self._clear_catalog_filter()
        self._render_catalog()

    def _clear_catalog_filter(self) -> None:
        search = self.query_one("#catalog-filter", CatalogFilter)
        # Without the Changed message, so the tree is not rebuilt a second time later.
        with search.prevent(CatalogFilter.Changed):
            search.value = ""

    def _render_catalog(self) -> None:
        """Rebuild the tree with the tables matching the filter (no database access)."""
        term = self.query_one("#catalog-filter", CatalogFilter).value.strip().casefold()
        tree = self.query_one("#catalog", CatalogTree)
        tree.clear()
        tree.root.set_label("banco")
        total = shown = 0
        for schema, tables in self._catalog:
            matching = [table for table in tables if term in table.name.casefold()]
            total += len(tables)
            shown += len(matching)
            if not matching:
                continue
            schema_node = tree.root.add(schema, expand=True)
            for table in matching:
                icon = "◇" if table.kind == "view" else "▦"
                node = schema_node.add(f"{icon} {table.name}", data=table, allow_expand=True)
                # Columns already read are kept, so filtering never reads them again.
                for column in table.columns or []:
                    node.add_leaf(column_label(column), data=column)
        tree.root.expand()
        title = f"CATÁLOGO  •  {shown} de {total}" if term else "CATÁLOGO"
        self.query_one("#catalog-title", Static).update(title)

    def _find_table_node(self, table: TableRef) -> TreeNode | None:
        for schema_node in self.query_one("#catalog", CatalogTree).root.children:
            for node in schema_node.children:
                if node.data is table:
                    return node
        return None

    @on(CatalogFilter.Changed, "#catalog-filter")
    def _catalog_filter_changed(self) -> None:
        self._render_catalog()

    @on(CatalogFilter.Submitted, "#catalog-filter")
    def _catalog_filter_submitted(self) -> None:
        # Enter in the filter goes to the first table found.
        tree = self.query_one("#catalog", CatalogTree)
        first = next((node for schema_node in tree.root.children for node in schema_node.children), None)
        tree.focus()
        if first is not None:
            self.call_after_refresh(tree.move_cursor, first)

    @on(Tree.NodeExpanded, "#catalog")
    def _table_expanded(self, event: Tree.NodeExpanded) -> None:
        table = event.node.data
        if isinstance(table, TableRef) and table.columns is None and not event.node.children:
            event.node.add_leaf(Text("carregando…", style="dim italic"))
            self._load_columns(table, open_detail=False)

    @on(CatalogTree.TableOpened)
    def _table_opened(self, event: CatalogTree.TableOpened) -> None:
        table = event.node.data
        if table.columns is None:
            self._load_columns(table, open_detail=True)
        else:
            self.push_screen(TableDetailScreen(table))

    @work(thread=True, group="columns")
    def _load_columns(self, table: TableRef, open_detail: bool) -> None:
        if self.database is None:
            return
        try:
            columns = self.database.describe_table(table.schema, table.name)
        except Exception as error:
            self.call_from_thread(
                self.notify, f"Não foi possível ler as colunas de {table.name}: {error}", severity="error"
            )
            return
        self.call_from_thread(self._show_columns, table, columns, open_detail)

    def _show_columns(self, table: TableRef, columns: list[ColumnInfo], open_detail: bool) -> None:
        table.columns = columns
        # Look the node up again: the filter may have rebuilt the tree meanwhile.
        node = self._find_table_node(table)
        if node is not None:
            node.remove_children()
            for column in columns:
                node.add_leaf(column_label(column), data=column)
            self.call_after_refresh(self._focus_pending_column)
        if open_detail:
            self.push_screen(TableDetailScreen(table))

    # --- column search (Ctrl+F) -------------------------------------------------

    def action_search_columns(self) -> None:
        if self._tabs_blocked():
            return
        if not self.database:
            self.notify("Conecte a um banco antes de buscar colunas.", severity="warning")
            return
        screen = ColumnSearchScreen(self._column_index)
        self.push_screen(screen, self._column_chosen)
        if self._column_index is None:
            self._load_column_index(screen)

    @work(thread=True, exclusive=True, group="column-index")
    def _load_column_index(self, screen: ColumnSearchScreen) -> None:
        database = self.database
        if database is None:
            return
        try:
            hits = database.column_index([schema for schema, _ in self._catalog])
        except Exception as error:
            self.call_from_thread(screen.show_error, f"Não foi possível ler as colunas do banco: {error}")
            return
        if database is self.database:
            self._column_index = hits
        self.call_from_thread(screen.set_items, hits)

    def _column_chosen(self, hit: ColumnHit | None) -> None:
        """Show the chosen column in the catalog: its table expanded, cursor on it."""
        if hit is None:
            return
        table = next(
            (
                table
                for schema, tables in self._catalog
                if schema == hit.schema
                for table in tables
                if table.name == hit.table
            ),
            None,
        )
        if table is None:
            self.notify(f"A tabela {hit.table} não está no catálogo.", severity="warning")
            return
        self.query_one("#catalog-panel").display = True
        self._clear_catalog_filter()
        self._render_catalog()
        node = self._find_table_node(table)
        if node is None:
            return
        tree = self.query_one("#catalog", CatalogTree)
        tree.focus()
        self._pending_column = (table, hit.column)
        node.expand()  # reads the columns the first time (see _table_expanded)
        self.call_after_refresh(tree.move_cursor, node)
        self.call_after_refresh(self._focus_pending_column)

    def _focus_pending_column(self) -> None:
        if self._pending_column is None:
            return
        table, column = self._pending_column
        node = self._find_table_node(table)
        if node is None:
            return
        leaf = next(
            (child for child in node.children if isinstance(child.data, ColumnInfo) and child.data.name == column),
            None,
        )
        if leaf is None:
            return  # columns still loading; _show_columns calls again
        self._pending_column = None
        self.query_one("#catalog", CatalogTree).move_cursor(leaf)

    # --- jump to a result column (Ctrl+G) ---------------------------------------

    def action_jump_column(self) -> None:
        if self._tabs_blocked():
            return
        tab = self.active_tab
        result = tab.last_result
        if result is None or not result.columns or not tab.table.display:
            self.notify("Execute uma consulta com resultado antes.", severity="warning")
            return
        self.push_screen(
            ColumnJumpScreen(list(enumerate(result.columns))),
            lambda choice: self._jump_chosen(tab, choice),
        )

    def _jump_chosen(self, tab: QueryTab, choice: tuple[int, str] | None) -> None:
        if choice is None:
            return
        index, name = choice
        tab.table.focus()
        tab.table.scroll_to_column(index)
        self.notify(f"Coluna {name}", timeout=2)

    # --- export (Ctrl+E) ---------------------------------------------------------

    def action_export(self) -> None:
        screen = self.screen
        if isinstance(screen, RowDetailScreen):
            # In the row sheet, Ctrl+E exports the row being shown.
            columns, row = screen.current_row()
            self._export_in_background("row-json", QueryResult(columns, [row], 0.0), row)
            return
        if self._tabs_blocked():
            return
        tab = self.active_tab
        result = tab.last_result
        if result is None:
            self.notify("Execute uma consulta antes de exportar.", severity="warning")
            return
        self.push_screen(
            ExportScreen(has_table=bool(result.columns), directory=self.export_dir),
            lambda choice: self._export_chosen(tab, result, choice),
        )

    def _export_chosen(self, tab: QueryTab, result: QueryResult, choice: str | None) -> None:
        if choice is None:
            return
        if choice in TABLE_CHOICES and not result.columns:
            self.notify("Este comando não tem resultado em tabela.", severity="warning")
            return
        row = None
        if choice == "row-json":
            index = tab.table.cursor_row
            if not 0 <= index < len(result.rows):
                self.notify("Nenhuma linha selecionada.", severity="warning")
                return
            row = result.rows[index]
        self._export_in_background(choice, result, row)

    @work(thread=True, group="export")
    def _export_in_background(self, choice: str, result: QueryResult, row: tuple | None) -> None:
        # A worker thread: building a big CSV must not freeze the screen.
        try:
            path = write_export(choice, result, self.export_dir, row=row)
        except Exception as error:
            self.call_from_thread(self.notify, f"Não foi possível exportar: {error}", severity="error")
            return
        message = f"Exportado em {path}"
        if result.truncated and choice != "row-json":
            message += f"\nSó {len(result.rows)} linhas: o resultado foi limitado por --limit."
        self.call_from_thread(self.notify, message, timeout=10)

    # --- misc -----------------------------------------------------------------

    def action_show_help(self) -> None:
        # Works over any window; pressed again with the list open, it closes.
        if isinstance(self.screen, HelpScreen):
            self.screen.dismiss(None)
        else:
            self.push_screen(HelpScreen())

    def action_focus_editor(self) -> None:
        self.active_tab.editor.focus()

    def action_toggle_catalog(self) -> None:
        """Show the catalog and focus its filter; pressed inside the catalog, hide it."""
        panel = self.query_one("#catalog-panel")
        search = self.query_one("#catalog-filter", CatalogFilter)
        if not panel.display:
            panel.display = True
            search.focus()
        elif self.focused is not None and panel in self.focused.ancestors_with_self:
            panel.display = False
            self.active_tab.editor.focus()
        else:
            search.focus()

    def on_unmount(self) -> None:
        # Leaving without COMMIT undoes the pending changes (dispose alone would
        # not close connections still held by a tab).
        for transaction in list(self._open_transactions):
            try:
                transaction.rollback()
            except Exception:
                pass
        if self.database:
            self.database.dispose()
