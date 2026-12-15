import pytest

from querydeck.security import validate_read_only


@pytest.mark.parametrize(
    "sql",
    [
        "select * from users",
        "-- relatório\nSELECT 1",
        "WITH totals AS (SELECT 1) SELECT * FROM totals",
        "SELECT * FROM t WHERE status = 'DELETE' AND obs LIKE '%update%'",
        "SELECT REPLACE(nome, 'a', 'b') FROM t",
        "SELECT * FROM t ORDER BY id DESC",
        "SELECT 1 -- INTO OUTFILE '/tmp/x'",
        "EXPLAIN SELECT * FROM t",
        "SHOW TABLES",
        "DESCRIBE t",
        "PRAGMA table_info(t)",
        "PRAGMA journal_mode",
    ],
)
def test_reading_is_allowed(sql) -> None:
    assert validate_read_only(sql) == (True, "")


def test_update_is_blocked() -> None:
    allowed, message = validate_read_only("UPDATE users SET active = false")
    assert not allowed
    assert "UPDATE" in message


def test_multiple_statements_are_blocked() -> None:
    allowed, message = validate_read_only("SELECT 1; SELECT 2")
    assert not allowed
    assert "uma instrução" in message


@pytest.mark.parametrize(
    "sql, expected",
    [
        # The holes the first-word filter let through.
        ("WITH x AS (DELETE FROM t RETURNING *) SELECT * FROM x", "DELETE"),
        ("EXPLAIN ANALYZE DELETE FROM t", "DELETE"),
        ("SELECT * INTO nova FROM t", "INTO"),
        ("SELECT * FROM t INTO OUTFILE '/tmp/x.csv'", "INTO"),
        ("SELECT id INTO @x FROM t LIMIT 1", "INTO"),
        ("SELECT * FROM t FOR UPDATE", "FOR UPDATE"),
        ("SELECT * FROM t FOR SHARE", "FOR SHARE"),
        ("SELECT * FROM t LOCK IN SHARE MODE", "LOCK IN SHARE MODE"),
        ("SELECT pg_terminate_backend(123)", "pg_terminate_backend"),
        ("SELECT set_config('default_transaction_read_only', 'off', false)", "set_config"),
        ("SELECT nextval('seq')", "nextval"),
        ("PRAGMA journal_mode=DELETE", "DELETE"),
        ("PRAGMA query_only = OFF", "query_only"),
        ("PRAGMA query_only(0)", "query_only"),
        ("PRAGMA optimize", "optimize"),
    ],
)
def test_hidden_writes_are_blocked(sql, expected) -> None:
    allowed, message = validate_read_only(sql)
    assert not allowed
    assert expected in message
