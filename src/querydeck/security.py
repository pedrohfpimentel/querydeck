from __future__ import annotations

import sqlparse
from sqlparse.sql import Statement
from sqlparse.tokens import Comment, Keyword, Whitespace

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


def _first_keyword(statement: Statement) -> str:
    for token in statement.flatten():
        if token.ttype in Whitespace or token.ttype in Comment:
            continue
        return token.value.upper()
    return ""


def validate_read_only(sql: str) -> tuple[bool, str]:
    """Reject empty, multiple, or visibly mutating SQL statements."""
    statements = [item for item in sqlparse.parse(sql) if str(item).strip()]
    if not statements:
        return False, "Digite uma consulta antes de executar."
    if len(statements) > 1:
        return False, "Execute uma instrução por vez no modo somente leitura."

    first = _first_keyword(statements[0])
    if first not in READ_ONLY_KEYWORDS:
        return False, f"{first or 'Este comando'} está bloqueado no modo somente leitura."
    return True, ""

