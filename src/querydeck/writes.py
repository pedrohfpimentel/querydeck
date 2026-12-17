"""Safer writes, only with --allow-write.

Before an UPDATE or DELETE runs, the same WHERE becomes a SELECT that shows
which rows (and how many) will change; on an UPDATE also each changed column's
current and new value. The command then runs inside a transaction that is not
committed: the user checks it and chooses COMMIT or ROLLBACK.

Only the simple form gets a preview: one table, optional alias, SET, WHERE,
ORDER BY, LIMIT. Anything else (JOIN, several tables, INSERT, DDL…) is never
guessed: the window says there is no preview and asks for confirmation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlparse
from rich.markup import escape
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static
from sqlparse.tokens import Comment, Name, String

from querydeck.database import QueryResult
from querydeck.tabs import render_cell
from querydeck.security import validate_read_only

PREVIEW_ROWS = 200
"""Rows shown in the preview window (the count covers all of them)."""

DDL_KEYWORDS = {"CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME", "GRANT", "REVOKE"}

_IDENT = r'(?:`[^`]+`|"[^"]+"|\[[^\]]+\]|[A-Za-z_][\w$]*)'
_TABLE = re.compile(
    rf"^(?P<table>{_IDENT}(?:\s*\.\s*{_IDENT})?)(?:\s+(?:AS\s+)?(?P<alias>{_IDENT}))?$",
    re.IGNORECASE | re.DOTALL,
)
_COLUMN = re.compile(rf"^{_IDENT}(?:\s*\.\s*{_IDENT}){{0,2}}$", re.DOTALL)
_CLAUSE = re.compile(r"\b(WHERE|ORDER\s+BY|LIMIT|RETURNING|USING|JOIN|SET|FROM|OUTPUT)\b", re.IGNORECASE)
_RESERVED_ALIASES = {"WHERE", "SET", "ORDER", "LIMIT", "RETURNING", "USING", "JOIN", "FROM", "INNER", "LEFT", "RIGHT"}


@dataclass
class WritePlan:
    """What a writing command will do, and the SELECTs that preview it."""

    verb: str
    target: str = ""
    """The table as written in the command (with schema and alias, if any)."""
    preview_sql: str | None = None
    count_sql: str | None = None
    changes: list[str] = field(default_factory=list)
    """Columns an UPDATE changes."""
    has_where: bool = True
    reason: str = ""
    """Why there is no preview."""
    implicit_commit: bool = False
    """The server saves it at once (DDL in MySQL/MariaDB and SQLite): no ROLLBACK."""

    @property
    def previewable(self) -> bool:
        return self.preview_sql is not None


def analyze_write(sql: str, backend: str) -> WritePlan | None:
    """None for a read-only query; otherwise the plan for a writing command.

    Raises ValueError for an empty text or more than one statement.
    """
    statements = [item for item in sqlparse.parse(sql) if str(item).strip()]
    if not statements:
        raise ValueError("Digite uma consulta antes de executar.")
    if len(statements) > 1:
        raise ValueError("Execute uma instrução por vez.")
    if validate_read_only(sql)[0]:
        return None

    clean, masked = _clean_and_mask(statements[0])
    first = re.match(r"\s*(\w+)", masked)
    verb = first.group(1).upper() if first else "?"
    if verb == "DELETE":
        return _plan_delete(clean, masked, backend)
    if verb == "UPDATE":
        return _plan_update(clean, masked, backend)
    plan = WritePlan(verb, reason="A prévia de linhas existe só para UPDATE e DELETE simples.")
    # PostgreSQL runs DDL inside the transaction; MySQL/MariaDB commit at once,
    # and SQLite (through Python's driver) may too.
    plan.implicit_commit = verb in DDL_KEYWORDS and backend != "postgresql"
    return plan


# --- parsing --------------------------------------------------------------------


def _clean_and_mask(statement) -> tuple[str, str]:
    """Two copies of the statement with the same length (positions match).

    clean: comments blanked out, so slices can be pasted into new SQL.
    masked: also quoted text and quoted names blanked, so keywords are only
    found where they are code.
    """
    clean: list[str] = []
    masked: list[str] = []
    for token in statement.flatten():
        value = token.value
        if token.ttype in Comment:
            blank = re.sub(r"\S", " ", value)
            clean.append(blank)
            masked.append(blank)
        elif token.ttype in String or (token.ttype in Name and value.startswith("`")):
            clean.append(value)
            masked.append(value[0] + "x" * (len(value) - 2) + value[-1] if len(value) >= 2 else "x")
        else:
            clean.append(value)
            masked.append(value)
    clean_text, masked_text = "".join(clean), "".join(masked)
    end = len(masked_text)
    while end and masked_text[end - 1] in " \t\r\n;":
        end -= 1
    return clean_text[:end], masked_text[:end]


def _depths(masked: str) -> list[int]:
    """Parenthesis depth at each position (0 = top level of the statement)."""
    depth, result = 0, []
    for char in masked:
        if char == ")":
            depth = max(depth - 1, 0)
        result.append(depth)
        if char == "(":
            depth += 1
    return result


def _clauses(masked: str, depths: list[int], start: int) -> list[tuple[int, int, str]]:
    return [
        (match.start(), match.end(), " ".join(match.group(1).upper().split()))
        for match in _CLAUSE.finditer(masked, start)
        if depths[match.start()] == 0
    ]


def _in_order(names: list[str], allowed: list[str]) -> bool:
    positions = [allowed.index(name) if name in allowed else -1 for name in names]
    return all(position >= 0 for position in positions) and positions == sorted(set(positions))


def _parts(clean: str, clauses: list[tuple[int, int, str]]) -> dict[str, str]:
    parts = {}
    for index, (_, end, name) in enumerate(clauses):
        stop = clauses[index + 1][0] if index + 1 < len(clauses) else len(clean)
        parts[name] = clean[end:stop].strip()
    return parts


def _quote(label: str, backend: str) -> str:
    if backend in {"mysql", "mariadb"}:
        return "`" + label.replace("`", "``") + "`"
    return '"' + label.replace('"', '""') + '"'


def _unquote(name: str) -> str:
    """Last part of a (maybe qualified, maybe quoted) column name: c.`nome` → nome."""
    return re.findall(_IDENT, name)[-1].strip('`"[]')


def _target(text: str) -> re.Match[str] | None:
    match = _TABLE.match(text.strip())
    if match and match.group("alias") and match.group("alias").upper() in _RESERVED_ALIASES:
        return None
    return match


def _finish(plan: WritePlan, target: str, parts: dict[str, str], select_list: str) -> WritePlan:
    where = parts.get("WHERE", "")
    where_sql = f" WHERE {where}" if where else ""
    tail = ""
    if parts.get("ORDER BY"):
        tail += f" ORDER BY {parts['ORDER BY']}"
    if parts.get("LIMIT"):
        tail += f" LIMIT {parts['LIMIT']}"
    plan.target = target
    plan.has_where = bool(where)
    plan.preview_sql = f"SELECT {select_list} FROM {target}{where_sql}{tail}"
    plan.count_sql = f"SELECT COUNT(*) FROM (SELECT 1 AS linha FROM {target}{where_sql}{tail}) AS previa"
    return plan


def _plan_delete(clean: str, masked: str, backend: str) -> WritePlan:
    plan = WritePlan("DELETE")
    start = re.match(r"\s*DELETE\s+FROM\b", masked, re.IGNORECASE)
    if not start:
        plan.reason = "DELETE com modificadores ou de várias tabelas: sem prévia de linhas."
        return plan
    clauses = _clauses(masked, _depths(masked), start.end())
    if not _in_order([name for *_, name in clauses], ["WHERE", "ORDER BY", "LIMIT", "RETURNING"]):
        plan.reason = "DELETE com JOIN, USING ou várias tabelas: sem prévia de linhas."
        return plan
    target = clean[start.end() : clauses[0][0] if clauses else len(clean)].strip()
    if not _target(target):
        plan.reason = "DELETE de várias tabelas ou com modificadores: sem prévia de linhas."
        return plan
    return _finish(plan, target, _parts(clean, clauses), "*")


def _plan_update(clean: str, masked: str, backend: str) -> WritePlan:
    plan = WritePlan("UPDATE")
    start = re.match(r"\s*UPDATE\b", masked, re.IGNORECASE)
    assert start is not None
    depths = _depths(masked)
    clauses = _clauses(masked, depths, start.end())
    names = [name for *_, name in clauses]
    if not names or names[0] != "SET" or not _in_order(names, ["SET", "WHERE", "ORDER BY", "LIMIT", "RETURNING"]):
        plan.reason = "UPDATE com JOIN, FROM ou várias tabelas: sem prévia de linhas."
        return plan
    target = clean[start.end() : clauses[0][0]].strip()
    match = _target(target)
    if not match:
        plan.reason = "UPDATE de várias tabelas ou com modificadores: sem prévia de linhas."
        return plan

    set_start = clauses[0][1]
    set_end = clauses[1][0] if len(clauses) > 1 else len(clean)
    commas = [i for i in range(set_start, set_end) if masked[i] == "," and depths[i] == 0]
    bounds = [set_start, *(i + 1 for i in commas), set_end + 1]
    selected: list[str] = []
    for begin, stop in zip(bounds, bounds[1:]):
        stop -= 1  # skip the comma (or the virtual one at the end)
        equals = next((i for i in range(begin, stop) if masked[i] == "=" and depths[i] == 0), None)
        if equals is None:
            plan.reason = "Não entendi o SET deste UPDATE: sem prévia de linhas."
            return plan
        column, expression = clean[begin:equals].strip(), clean[equals + 1 : stop].strip()
        if not _COLUMN.match(column) or not expression:
            plan.reason = "Não entendi o SET deste UPDATE: sem prévia de linhas."
            return plan
        name = _unquote(column)
        plan.changes.append(name)
        selected.append(f"{column} AS {_quote(name + ' (atual)', backend)}")
        selected.append(f"({expression}) AS {_quote(name + ' (novo)', backend)}")
    reference = match.group("alias") or match.group("table")
    selected.append(f"{reference}.*")
    return _finish(plan, target, _parts(clean, clauses), ", ".join(selected))


# --- texts ----------------------------------------------------------------------


def implicit_commit_warning(backend: str) -> str:
    if backend in {"mysql", "mariadb"}:
        return (
            "Atenção: no MySQL/MariaDB este comando grava na hora (COMMIT implícito), "
            "junto com o que estiver pendente nesta aba, e não pode ser desfeito."
        )
    return "Atenção: este comando pode gravar na hora e não ser desfeito pelo ROLLBACK."


def preview_lines(plan: WritePlan, count: int | None, shown: int, error: str | None, backend: str) -> list[str]:
    """The explanation at the top of the preview window (Rich markup)."""
    lines: list[str] = []
    if plan.previewable and error is None and count is not None:
        if count == 0:
            lines.append("[bold]Nenhuma linha será afetada.[/bold]")
        else:
            action = "alterada(s)" if plan.verb == "UPDATE" else "apagada(s)"
            lines.append(f"[bold]{count} linha(s) será(ão) {action}.[/bold]")
            if shown < count:
                lines.append(f"Mostrando as primeiras {shown}.")
        if plan.changes:
            columns = ", ".join(escape(name) for name in plan.changes)
            lines.append(f"Colunas alteradas: {columns}. Veja “(atual)” e “(novo)” no começo de cada linha.")
    if not plan.has_where:
        lines.append("[bold red]Sem WHERE: TODAS as linhas da tabela.[/bold red]")
    if error is not None:
        lines.append(f"[yellow]Não foi possível montar a prévia:[/yellow] {escape(error)}")
    elif not plan.previewable:
        lines.append(f"[yellow]{escape(plan.reason)}[/yellow]")
    if plan.implicit_commit:
        lines.append(f"[bold red]{escape(implicit_commit_warning(backend))}[/bold red]")
    else:
        lines.append("Ao executar, nada é gravado ainda: depois você escolhe COMMIT ou ROLLBACK.")
    return lines


# --- windows --------------------------------------------------------------------


class WritePreviewScreen(ModalScreen[bool]):
    """Which rows will change; Enter runs the command (still without saving)."""

    CSS = """
    WritePreviewScreen { align: center middle; background: $background 70%; }
    #write-preview { width: 92%; height: 85%; padding: 0 1; border: thick $warning; background: $surface; }
    #write-preview-title { height: 1; color: $warning; text-style: bold; }
    #write-preview-text { margin: 1 0; }
    #write-preview-table { height: 1fr; }
    #write-preview-hint { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        # Priority: the table would take Enter to select a row.
        Binding("enter", "confirm", "Executar", priority=True),
        Binding("escape", "cancel", "Cancelar"),
    ]

    def __init__(
        self,
        plan: WritePlan,
        *,
        count: int | None,
        preview: QueryResult | None,
        error: str | None,
        backend: str,
    ) -> None:
        super().__init__()
        self.plan = plan
        self.count = count
        self.preview = preview
        self.error = error
        self.backend = backend

    def compose(self) -> ComposeResult:
        plan = self.plan
        title = f"{plan.verb} em {plan.target}" if plan.target else plan.verb
        shown = len(self.preview.rows) if self.preview else 0
        with Vertical(id="write-preview"):
            yield Static(Text(f"Confirmar alteração: {title}"), id="write-preview-title")
            text = "\n".join(preview_lines(plan, self.count, shown, self.error, self.backend))
            yield Static(text, id="write-preview-text")
            if self.preview and self.preview.columns:
                table = DataTable(id="write-preview-table", zebra_stripes=True, cursor_type="row")
                table.add_columns(*self.preview.columns)
                table.add_rows([render_cell(value) for value in row] for row in self.preview.rows)
                yield table
            yield Static("Enter executar (sem gravar ainda)  •  Esc cancelar", id="write-preview-hint")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


def pending_lines(statements: list[str], affected: int, limit: int = 5) -> list[str]:
    lines = [f"Pendente nesta aba: {len(statements)} comando(s), {affected} linha(s) afetada(s)."]
    for sql in statements[-limit:]:
        one_line = " ".join(sql.split())
        lines.append(f"  • {escape(one_line[:100])}{'…' if len(one_line) > 100 else ''}")
    if len(statements) > limit:
        lines.append(f"  (e mais {len(statements) - limit} anterior(es))")
    return lines


class TransactionScreen(ModalScreen[str | None]):
    """COMMIT, ROLLBACK or decide later (the transaction stays open)."""

    CSS = """
    TransactionScreen { align: center middle; background: $background 70%; }
    #transaction { width: 80%; height: auto; max-height: 90%; padding: 0 1; border: thick $warning; background: $surface; }
    #transaction-title { height: 1; color: $warning; text-style: bold; }
    #transaction-text { margin: 1 0; }
    #transaction-options { margin-bottom: 1; }
    """
    BINDINGS = [
        Binding("c", "choose('commit')", "COMMIT"),
        Binding("d", "choose('rollback')", "ROLLBACK"),
        Binding("escape", "choose('')", "Depois"),
    ]

    def __init__(self, headline: str, statements: list[str], affected: int) -> None:
        super().__init__()
        self.headline = headline
        self.statements = statements
        self.affected = affected

    def compose(self) -> ComposeResult:
        lines = [self.headline] if self.headline else []
        lines.append("[bold yellow]Ainda NÃO foi gravado.[/bold yellow]")
        lines += pending_lines(self.statements, self.affected)
        with Vertical(id="transaction"):
            yield Static("Transação aberta", id="transaction-title")
            yield Static("\n".join(lines), id="transaction-text")
            yield Static(
                "[bold green]C[/bold green]  COMMIT: gravar de vez\n"
                "[bold red]D[/bold red]  ROLLBACK: desfazer tudo o que está pendente nesta aba\n"
                "[bold]Esc[/bold]  decidir depois (confira com SELECT nesta aba; F8 volta aqui)",
                id="transaction-options",
            )

    def action_choose(self, choice: str) -> None:
        self.dismiss(choice or None)
