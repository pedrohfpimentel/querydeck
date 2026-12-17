"""The "Ver comandos" window: every shortcut, grouped by where it works."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Static

HELP_ENTRIES: list[tuple[str, str, str]] = [
    # (onde, atalho, o que faz)
    ("Geral", "F1 ou Ctrl+O", "ver esta lista de comandos"),
    ("Geral", "Ctrl+Q", "sair"),
    ("Geral", "Ctrl+L", "voltar para o editor"),
    ("Geral", "Ctrl+R", "histórico de consultas (Enter leva a consulta para o editor)"),
    ("Editor", "F5 ou Ctrl+J", "executar a consulta, ou só o trecho selecionado"),
    ("Editor", "Ctrl+Z / Ctrl+Y", "desfazer / refazer"),
    ("Editor", "Home / End", "início / fim da linha"),
    ("Abas", "Ctrl+T", "nova aba de consulta"),
    ("Abas", "Ctrl+W", "fechar a aba atual (a última não fecha)"),
    ("Abas", "Alt+← / Alt+→", "aba anterior / próxima (ou clique no nome da aba)"),
    ("Resultado", "Enter ou duplo clique", "abrir a ficha da linha (campo: valor)"),
    ("Resultado", "Ctrl+G", "ir para uma coluna do resultado, pelo nome"),
    ("Resultado", "← / →", "rolar as colunas"),
    ("Resultado", "Ctrl+E", "exportar: CSV, JSON, linha atual ou evidência em Markdown"),
    ("Ficha da linha", "↑ / ↓", "linha anterior / próxima"),
    ("Ficha da linha", "digitar", "filtrar os campos pelo nome (ex.: tel)"),
    ("Ficha da linha", "PgUp / PgDn", "rolar os campos"),
    ("Ficha da linha", "Ctrl+E", "exportar a linha mostrada em JSON"),
    ("Ficha da linha", "Esc", "limpar o filtro; de novo, fechar"),
    ("Catálogo", "Ctrl+B", "mostrar o catálogo e ir para o filtro; dentro dele, ocultar"),
    ("Catálogo", "digitar no filtro", "mostrar só as tabelas com esse trecho no nome (Esc limpa)"),
    ("Catálogo", "clique ou Espaço", "expandir / recolher as colunas de uma tabela"),
    ("Catálogo", "Enter ou duplo clique", "abrir a janela de colunas (tipo, nulo, chave, comentário)"),
    ("Busca", "Ctrl+F", "buscar uma coluna no banco inteiro (nome, tabela.coluna ou comentário)"),
    ("Alterações", "--allow-write", "liberar UPDATE/DELETE/INSERT (sem ele, tudo é somente leitura)"),
    ("Alterações", "F5 num UPDATE/DELETE", "mostra quais e quantas linhas mudam; Enter executa, Esc cancela"),
    ("Alterações", "depois de executar", "nada é gravado ainda: C = COMMIT, D = ROLLBACK, Esc = decidir depois"),
    ("Alterações", "F8", "transação aberta: escolher COMMIT ou ROLLBACK"),
    ("Alterações", "fechar aba ou sair", "sem COMMIT, as alterações pendentes são desfeitas"),
    ("Terminal", "Shift + arrastar", "selecionar texto da tela para copiar"),
]


class HelpScreen(ModalScreen[None]):
    CSS = """
    HelpScreen { align: center middle; background: $background 70%; }
    #help { width: 90%; height: 90%; padding: 0 1; border: round $accent; background: $surface; }
    #help-title { height: 1; color: $accent; text-style: bold; }
    #help-filter { margin: 1 0; }
    #help-table { height: 1fr; }
    #help-footer { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "close", "Fechar"),
        # Priority so the arrows scroll the list while typing in the filter.
        Binding("up", "cursor(-1)", "Anterior", priority=True),
        Binding("down", "cursor(1)", "Próxima", priority=True),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="help"):
            yield Static("Comandos do QueryDeck", id="help-title")
            yield Input(placeholder="Filtrar (ex.: exportar, aba, coluna)", id="help-filter")
            yield DataTable(id="help-table", zebra_stripes=True, cursor_type="row")
            yield Static("digite para filtrar  •  Esc limpar/fechar", id="help-footer")

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Onde", "Atalho", "O que faz")
        self.refresh_entries()
        self.query_one(Input).focus()

    def matching_entries(self) -> list[tuple[str, str, str]]:
        term = self.query_one(Input).value.strip().casefold()
        return [entry for entry in HELP_ENTRIES if term in " ".join(entry).casefold()]

    def refresh_entries(self) -> None:
        table = self.query_one(DataTable)
        table.clear()
        for where, keys, action in self.matching_entries():
            table.add_row(Text(where, style="dim"), Text(keys, style="bold cyan"), action)

    @on(Input.Changed)
    def _filter_changed(self) -> None:
        self.refresh_entries()

    def action_cursor(self, step: int) -> None:
        table = self.query_one(DataTable)
        if step < 0:
            table.action_cursor_up()
        else:
            table.action_cursor_down()

    def action_close(self) -> None:
        search = self.query_one(Input)
        if search.value:
            search.value = ""
        else:
            self.dismiss(None)
