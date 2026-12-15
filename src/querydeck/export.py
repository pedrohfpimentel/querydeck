"""Export results to files: CSV, JSON and a Markdown evidence block."""

from __future__ import annotations

import csv
import io
import json
import math
import os
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from querydeck.database import QueryResult

EVIDENCE_MAX_ROWS = 50
"""A card needs a sample, not thousands of rows; CSV/JSON carry the full result."""

EXPORT_CHOICES: list[tuple[str, str]] = [
    ("csv-excel", 'Resultado em CSV para Excel em português (";" e vírgula decimal)'),
    ("csv", 'Resultado em CSV padrão ("," e ponto decimal)'),
    ("json", "Resultado em JSON"),
    ("row-json", "Linha atual em JSON"),
    ("markdown", "Evidência em Markdown (consulta, banco, data e resultado)"),
]
TABLE_CHOICES = {"csv-excel", "csv", "json", "row-json"}
"""Choices that need a result with columns (not an UPDATE/DELETE)."""


# --- values -------------------------------------------------------------------


def unique_keys(columns: Sequence[str]) -> list[str]:
    """JSON keys for the columns; repeated names (a.id, b.id) become id, id_2…"""
    used: set[str] = set()
    keys = []
    for name in columns:
        key, number = name, 1
        while key in used:
            number += 1
            key = f"{name}_{number}"
        used.add(key)
        keys.append(key)
    return keys


def json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str, dict, list)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Decimal):
        # A float keeps up to 15 significant digits exactly; beyond that, text.
        if value.is_finite() and len(value.as_tuple().digits) <= 15:
            return float(value)
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex()
    return str(value)


def csv_value(value: Any, *, decimal_comma: bool = False) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (float, Decimal)):
        text = str(value)
        return text.replace(".", ",") if decimal_comma else text
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex()
    return str(value)


# --- formats ------------------------------------------------------------------


def to_csv(columns: Sequence[str], rows: Sequence[Sequence[Any]], *, excel_ptbr: bool) -> str:
    """Excel in Portuguese expects ";" between fields and a comma as decimal mark."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";" if excel_ptbr else ",", lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_value(value, decimal_comma=excel_ptbr) for value in row])
    return buffer.getvalue()


def to_json(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    keys = unique_keys(columns)
    data = [dict(zip(keys, (json_value(value) for value in row))) for row in rows]
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def row_to_json(columns: Sequence[str], row: Sequence[Any]) -> str:
    data = dict(zip(unique_keys(columns), (json_value(value) for value in row)))
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _md_cell(value: Any) -> str:
    if value is None:
        return "NULL"
    text = value if isinstance(value, str) else csv_value(value)
    return text.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def to_markdown(result: QueryResult, *, max_rows: int = EVIDENCE_MAX_ROWS) -> str:
    """Evidence ready to paste in a card or PR: query, database, time and result."""
    when = result.executed_at.strftime("%d/%m/%Y %H:%M:%S") if result.executed_at else "—"
    if result.columns:
        summary = f"{len(result.rows)} linha(s)"
        if result.truncated:
            summary += " (limitado por --limit)"
    else:
        summary = "comando executado"
        if result.affected is not None:
            summary += f", {result.affected} linha(s) afetada(s)"
    fence = "````" if "```" in result.sql else "```"
    lines = [
        "## Evidência",
        "",
        f"- **Banco:** `{result.database or '—'}`",
        f"- **Executada em:** {when}",
        f"- **Resultado:** {summary} • {result.elapsed_ms:.1f} ms",
        "",
        f"{fence}sql",
        result.sql.strip(),
        fence,
    ]
    if result.columns:
        shown = result.rows[:max_rows]
        align = []
        for index in range(len(result.columns)):
            first = next((row[index] for row in result.rows if row[index] is not None), None)
            align.append("--:" if _is_number(first) else "---")
        lines += [
            "",
            "| " + " | ".join(_md_cell(name) for name in result.columns) + " |",
            "| " + " | ".join(align) + " |",
        ]
        lines += ["| " + " | ".join(_md_cell(value) for value in row) + " |" for row in shown]
        if not result.rows:
            lines += ["", "_Nenhuma linha._"]
        elif len(result.rows) > len(shown):
            lines += ["", f"_Mostrando {len(shown)} de {len(result.rows)} linhas._"]
    return "\n".join(lines) + "\n"


def render_export(choice: str, result: QueryResult, *, row: Sequence[Any] | None = None) -> tuple[str, str, str]:
    """Return (content, file extension, encoding) for an export choice."""
    if choice == "csv-excel":
        # The BOM (utf-8-sig) makes Excel read accents correctly.
        return to_csv(result.columns, result.rows, excel_ptbr=True), "csv", "utf-8-sig"
    if choice == "csv":
        return to_csv(result.columns, result.rows, excel_ptbr=False), "csv", "utf-8"
    if choice == "json":
        return to_json(result.columns, result.rows), "json", "utf-8"
    if choice == "row-json":
        if row is None:
            raise ValueError("nenhuma linha escolhida")
        return row_to_json(result.columns, row), "json", "utf-8"
    if choice == "markdown":
        return to_markdown(result), "md", "utf-8"
    raise ValueError(f"exportação desconhecida: {choice}")


# --- files --------------------------------------------------------------------


def _sudo_user_home() -> Path | None:
    """Home of the user who ran `sudo`, so exports don't end up in /root."""
    user = os.environ.get("SUDO_USER")
    if not user or not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    try:
        import pwd

        return Path(pwd.getpwnam(user).pw_dir)
    except (ImportError, KeyError):
        return None


def export_directory(custom: str | None = None) -> Path:
    if custom:
        return Path(custom).expanduser()
    return (_sudo_user_home() or Path.home()) / "querydeck-exports"


def _give_to_sudo_user(*paths: Path) -> None:
    uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if not (uid and gid and hasattr(os, "chown") and hasattr(os, "geteuid") and os.geteuid() == 0):
        return
    for path in paths:
        try:
            os.chown(path, int(uid), int(gid))
        except OSError:
            pass


def save_export(
    content: str, directory: Path, extension: str, *, encoding: str = "utf-8", now: datetime | None = None
) -> Path:
    """Write a new file named by date and time; never overwrites an older export."""
    # Exports may contain customer data: private folder and file, like the history.
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    path = directory / f"{stamp}.{extension}"
    number = 1
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    while True:
        try:
            descriptor = os.open(path, flags, 0o600)
            break
        except FileExistsError:
            number += 1
            path = directory / f"{stamp}_{number}.{extension}"
    # newline="": the content already has the line endings it needs (CSV uses \r\n).
    with os.fdopen(descriptor, "w", encoding=encoding, newline="") as file:
        file.write(content)
    _give_to_sudo_user(directory, path)
    return path


def write_export(choice: str, result: QueryResult, directory: Path, *, row: Sequence[Any] | None = None) -> Path:
    content, extension, encoding = render_export(choice, result, row=row)
    return save_export(content, directory, extension, encoding=encoding)


# --- menu ---------------------------------------------------------------------


class ExportScreen(ModalScreen[str | None]):
    """Choose what to export: arrows + Enter, a number key, or a click."""

    CSS = """
    ExportScreen { align: center middle; background: $background 70%; }
    #export { width: 76; height: auto; padding: 0 1; border: round $accent; background: $surface; }
    #export-title { height: 1; margin-bottom: 1; color: $accent; text-style: bold; }
    #export-options { height: auto; max-height: 12; }
    #export-help { height: 1; margin-top: 1; color: $text-muted; }
    """
    BINDINGS = [Binding("escape", "close", "Fechar")] + [
        Binding(str(number), f"pick({number})", show=False) for number in range(1, len(EXPORT_CHOICES) + 1)
    ]

    def __init__(self, *, has_table: bool, directory: Path) -> None:
        super().__init__()
        self.has_table = has_table
        self.directory = directory

    def compose(self) -> ComposeResult:
        with Vertical(id="export"):
            yield Static("Exportar", id="export-title")
            yield OptionList(
                *[
                    Option(f"{number}  {label}", id=key, disabled=key in TABLE_CHOICES and not self.has_table)
                    for number, (key, label) in enumerate(EXPORT_CHOICES, start=1)
                ],
                id="export-options",
            )
            yield Static(f"Salva em {self.directory}  •  Esc fechar", id="export-help")

    def on_mount(self) -> None:
        options = self.query_one(OptionList)
        options.focus()
        options.highlighted = 0 if self.has_table else len(EXPORT_CHOICES) - 1

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def action_pick(self, number: int) -> None:
        key = EXPORT_CHOICES[number - 1][0]
        if key in TABLE_CHOICES and not self.has_table:
            self.notify("Este comando não tem resultado em tabela.", severity="warning")
            return
        self.dismiss(key)

    def action_close(self) -> None:
        self.dismiss(None)
