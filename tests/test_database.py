import pytest
from sqlalchemy.exc import OperationalError

from querydeck import database as database_module
from querydeck.database import Database


def test_sqlite_query() -> None:
    database = Database("sqlite:///:memory:", row_limit=2)
    result = database.execute("SELECT 1 AS id, 'Ada' AS name")
    assert result.columns == ["id", "name"]
    assert result.rows == [(1, "Ada")]
    database.dispose()


def _create_table(url: str) -> None:
    database = Database(url, allow_write=True)
    database.execute("CREATE TABLE t (x INTEGER)")
    database.dispose()


def _count(url: str) -> int:
    database = Database(url)
    count = database.execute("SELECT count(*) FROM t").rows[0][0]
    database.dispose()
    return count


def test_allow_write_commits(tmp_path) -> None:
    url = f"sqlite:///{tmp_path / 'w.db'}"
    _create_table(url)
    database = Database(url, allow_write=True)
    assert not database.server_read_only
    result = database.execute("INSERT INTO t VALUES (1), (2)")
    database.dispose()
    assert result.affected == 2
    assert _count(url) == 2


def test_server_refuses_writes_in_read_only_mode(tmp_path) -> None:
    # Barrier in the server itself: even a command that slips past the filter fails.
    url = f"sqlite:///{tmp_path / 'r.db'}"
    _create_table(url)
    database = Database(url)
    with pytest.raises(OperationalError):
        database.execute("INSERT INTO t VALUES (1), (2)")
    assert database.server_read_only
    database.dispose()
    assert _count(url) == 0


def test_rollback_still_protects_when_the_server_has_no_read_only_mode(tmp_path, monkeypatch) -> None:
    # A server without a read-only mode: the last barrier is the rollback.
    url = f"sqlite:///{tmp_path / 'n.db'}"
    _create_table(url)
    monkeypatch.setattr(database_module, "SERVER_READ_ONLY", {})
    database = Database(url)
    database.execute("INSERT INTO t VALUES (1), (2)")
    assert not database.server_read_only
    database.dispose()
    assert _count(url) == 0


def test_no_row_limit_by_default() -> None:
    database = Database("sqlite:///:memory:")
    result = database.execute(
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 5000) SELECT x FROM n"
    )
    database.dispose()
    assert len(result.rows) == 5000
    assert not result.truncated


def test_colons_in_literals_are_not_parameters() -> None:
    # text() used to read ":1" and ":abc" as bind parameters and fail.
    database = Database("sqlite:///:memory:")
    result = database.execute("""SELECT '{"a":1}' AS j, ':abc' AS c, '10:30' AS h""")
    database.dispose()
    assert result.rows == [('{"a":1}', ":abc", "10:30")]


def test_sql_reaches_the_driver_without_parameters(monkeypatch) -> None:
    # With no parameters, drivers like PyMySQL never apply "%" formatting,
    # so LIKE '%x%' works on MySQL too.
    database = Database("sqlite:///:memory:")
    calls = []
    original = database.engine.dialect.do_execute_no_params

    def spy(cursor, statement, context=None):
        calls.append(statement)
        return original(cursor, statement, context)

    monkeypatch.setattr(database.engine.dialect, "do_execute_no_params", spy)
    result = database.execute("SELECT 'ab%cd' LIKE '%c%' AS ok")
    database.dispose()
    assert calls == ["SELECT 'ab%cd' LIKE '%c%' AS ok"]
    assert result.rows == [(1,)]


def test_row_limit() -> None:
    database = Database("sqlite:///:memory:", row_limit=2)
    result = database.execute("SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3")
    assert len(result.rows) == 2
    assert result.truncated
    database.dispose()

