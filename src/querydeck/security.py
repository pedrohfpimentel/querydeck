"""Read-only filter: the first barrier, before the server's own read-only mode.

It reads the whole statement (ignoring quoted text and comments), not only the
first word, so writes hidden inside reading commands are refused too.
"""

from __future__ import annotations

import re

import sqlparse
from sqlparse.sql import Statement
from sqlparse.tokens import Comment, Name, String, Whitespace

READ_ONLY_KEYWORDS = {
    "SELECT",
    "WITH",
    "EXPLAIN",
    "SHOW",
    "DESCRIBE",
    "DESC",
    "PRAGMA",
    "VALUES",
    "TABLE",
}

WRITE_KEYWORDS = {"INSERT", "UPDATE", "DELETE", "MERGE", "UPSERT"}
"""Data changes anywhere in the statement: WITH x AS (DELETE…), EXPLAIN ANALYZE DELETE…
(REPLACE is left out: it is also a string function; REPLACE INTO is caught by INTO.)"""

LOCKING_CLAUSES = ("FOR UPDATE", "FOR NO KEY UPDATE", "FOR SHARE", "FOR KEY SHARE", "LOCK IN SHARE MODE")
"""Row locks block other users until the transaction ends."""

IMMEDIATE_FUNCTIONS = {
    # PostgreSQL functions whose effect happens at once and is not undone by a rollback.
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "pg_switch_wal",
    "pg_create_restore_point",
    "set_config",
    "nextval",
    "setval",
    "lo_import",
    "lo_export",
    "lo_unlink",
    "dblink_exec",
    "pg_advisory_lock",
    "pg_advisory_xact_lock",
    # MySQL.
    "get_lock",
}

READ_PRAGMAS_WITH_ARGUMENT = {
    "table_info",
    "table_xinfo",
    "table_list",
    "index_list",
    "index_info",
    "index_xinfo",
    "foreign_key_list",
    "foreign_key_check",
    "integrity_check",
    "quick_check",
}
WRITE_PRAGMAS = {"optimize", "incremental_vacuum", "wal_checkpoint", "shrink_memory"}
PRAGMA_PATTERN = re.compile(r"^\s*PRAGMA\s+(?:\w+\.)?(\w+)\s*([=(])?", re.IGNORECASE)


def _meaningful_tokens(statement: Statement) -> list:
    return [token for token in statement.flatten() if token.ttype not in Whitespace and token.ttype not in Comment]


def _first_keyword(statement: Statement) -> str:
    tokens = _meaningful_tokens(statement)
    return tokens[0].value.upper() if tokens else ""


def _code_text(tokens: list) -> str:
    """The statement upper case and single spaced, with quoted text emptied."""
    words = ("''" if token.ttype in String else " ".join(token.value.upper().split()) for token in tokens)
    return " ".join(words)


def _check_pragma(sql: str) -> str | None:
    match = PRAGMA_PATTERN.match(sqlparse.format(sql, strip_comments=True))
    if not match:
        return None
    name, argument = match.group(1).lower(), match.group(2)
    if argument == "=" or name in WRITE_PRAGMAS:
        return f"PRAGMA {name} altera o banco e está bloqueado no modo somente leitura."
    if argument == "(" and name not in READ_PRAGMAS_WITH_ARGUMENT:
        return f"PRAGMA {name}(…) altera o banco e está bloqueado no modo somente leitura."
    return None


def validate_read_only(sql: str) -> tuple[bool, str]:
    """Reject empty, multiple or mutating SQL statements."""
    statements = [item for item in sqlparse.parse(sql) if str(item).strip()]
    if not statements:
        return False, "Digite uma consulta antes de executar."
    if len(statements) > 1:
        return False, "Execute uma instrução por vez no modo somente leitura."

    statement = statements[0]
    first = _first_keyword(statement)
    if first not in READ_ONLY_KEYWORDS:
        return False, f"{first or 'Este comando'} está bloqueado no modo somente leitura."

    tokens = _meaningful_tokens(statement)
    # Locks first: the UPDATE of "FOR UPDATE" is not a data change.
    code = f" {_code_text(tokens)} "
    for clause in LOCKING_CLAUSES:
        if f" {clause} " in code:
            return False, f"{clause} trava linhas para outros usuários e está bloqueado no modo somente leitura."

    for token in tokens:
        if not token.is_keyword:
            continue
        word = token.value.upper()
        if word in WRITE_KEYWORDS:
            return False, f"{word} dentro da consulta altera dados e está bloqueado no modo somente leitura."
        if word == "INTO":
            return False, (
                "SELECT … INTO grava o resultado (numa tabela, arquivo ou variável) "
                "e está bloqueado no modo somente leitura."
            )

    for token in tokens:
        if token.ttype in Name and token.value.lower() in IMMEDIATE_FUNCTIONS:
            return False, (
                f"{token.value}() tem efeito imediato, que não é desfeito, "
                "e está bloqueado no modo somente leitura."
            )

    if first == "PRAGMA":
        problem = _check_pragma(sql)
        if problem:
            return False, problem
    return True, ""
