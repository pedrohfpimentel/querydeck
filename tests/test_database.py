from querydeck.database import Database


def test_sqlite_query() -> None:
    database = Database("sqlite:///:memory:", row_limit=2)
    result = database.execute("SELECT 1 AS id, 'Ada' AS name")
    assert result.columns == ["id", "name"]
    assert result.rows == [(1, "Ada")]
    database.dispose()


def _count_after_insert(url: str, *, allow_write: bool) -> tuple[int | None, int]:
    database = Database(url, allow_write=True)
    database.execute("CREATE TABLE t (x INTEGER)")
    database.dispose()

    database = Database(url, allow_write=allow_write)
    result = database.execute("INSERT INTO t VALUES (1), (2)")
    count = database.execute("SELECT count(*) FROM t").rows[0][0]
    database.dispose()
    return result.affected, count


def test_allow_write_commits(tmp_path) -> None:
    affected, count = _count_after_insert(f"sqlite:///{tmp_path / 'w.db'}", allow_write=True)
    assert affected == 2
    assert count == 2


def test_read_only_mode_never_commits(tmp_path) -> None:
    # Second barrier: even a command that slips past validate_read_only is rolled back.
    _, count = _count_after_insert(f"sqlite:///{tmp_path / 'r.db'}", allow_write=False)
    assert count == 0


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

