import sqlite3

import pytest

from querydeck.app import QueryDeckApp
from querydeck.database import Database
from querydeck.writes import TransactionScreen, WritePreviewScreen, analyze_write, preview_lines


# --- analysis -------------------------------------------------------------------


def test_reading_queries_have_no_plan() -> None:
    assert analyze_write("SELECT * FROM cliente WHERE nome LIKE '%DELETE%'", "mysql") is None


@pytest.mark.parametrize("sql", ["", "SELECT 1; SELECT 2"])
def test_empty_or_several_statements_are_refused(sql: str) -> None:
    with pytest.raises(ValueError):
        analyze_write(sql, "mysql")


def test_delete_preview_keeps_where_order_and_limit() -> None:
    plan = analyze_write("DELETE FROM logs WHERE nivel = 'DEBUG' -- antigos\nORDER BY id LIMIT 10;", "mysql")
    assert plan is not None and plan.previewable
    assert plan.target == "logs"
    assert plan.preview_sql == "SELECT * FROM logs WHERE nivel = 'DEBUG' ORDER BY id LIMIT 10"
    assert plan.count_sql == (
        "SELECT COUNT(*) FROM (SELECT 1 AS linha FROM logs WHERE nivel = 'DEBUG' ORDER BY id LIMIT 10) AS previa"
    )


def test_update_preview_shows_current_and_new_values() -> None:
    plan = analyze_write("UPDATE loja.clientes c SET c.score = score + 10, `ativo` = 0 WHERE c.uf = 'SP'", "mysql")
    assert plan is not None and plan.previewable
    assert plan.changes == ["score", "ativo"]
    assert plan.preview_sql == (
        "SELECT c.score AS `score (atual)`, (score + 10) AS `score (novo)`, "
        "`ativo` AS `ativo (atual)`, (0) AS `ativo (novo)`, c.* "
        "FROM loja.clientes c WHERE c.uf = 'SP'"
    )


def test_keywords_inside_text_or_parentheses_do_not_confuse() -> None:
    plan = analyze_write(
        "UPDATE t SET nota = 'where, set', total = (SELECT MAX(x) FROM y WHERE y.id = t.id) WHERE id = 1", "postgresql"
    )
    assert plan is not None and plan.previewable
    assert plan.changes == ["nota", "total"]
    assert plan.preview_sql.endswith('t.* FROM t WHERE id = 1')
    assert '"nota (novo)"' in plan.preview_sql


def test_missing_where_is_flagged() -> None:
    plan = analyze_write("DELETE FROM logs", "sqlite")
    assert plan is not None and plan.previewable and not plan.has_where
    assert any("TODAS" in line for line in preview_lines(plan, 5, 5, None, "sqlite"))


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE a JOIN b ON a.id = b.a_id SET a.x = 1 WHERE b.y = 2",
        "UPDATE a, b SET a.x = b.x WHERE a.id = b.id",
        "UPDATE a SET x = b.x FROM b WHERE a.id = b.id",
        "DELETE a FROM a JOIN b ON a.id = b.id",
        "DELETE FROM a USING b WHERE a.id = b.id",
        "INSERT INTO a (x) VALUES (1)",
    ],
)
def test_complex_commands_are_not_guessed(sql: str) -> None:
    plan = analyze_write(sql, "mysql")
    assert plan is not None
    assert not plan.previewable
    assert plan.reason


def test_ddl_commits_at_once_except_in_postgresql() -> None:
    assert analyze_write("DROP TABLE x", "mysql").implicit_commit
    assert not analyze_write("DROP TABLE x", "postgresql").implicit_commit


# --- transaction --------------------------------------------------------------------


def _count(path, where: str = "") -> int:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(f"SELECT COUNT(*) FROM cliente {where}").fetchone()[0]
    finally:
        connection.close()


@pytest.fixture
def clients(sample_db: str) -> str:
    path = sample_db.removeprefix("sqlite:///")
    connection = sqlite3.connect(path)
    connection.executemany(
        "INSERT INTO cliente (id, nome, ativo) VALUES (?, ?, ?)", [(1, "Ana", 1), (2, "Bruno", 1), (3, "Carla", 0)]
    )
    connection.commit()
    connection.close()
    return sample_db


def test_transaction_preview_then_rollback_and_commit(clients: str) -> None:
    path = clients.removeprefix("sqlite:///")
    database = Database(clients, allow_write=True)
    plan = analyze_write("UPDATE cliente SET ativo = 0 WHERE ativo = 1", "sqlite")

    transaction = database.begin()
    count, preview = transaction.preview(plan.count_sql, plan.preview_sql, 200)
    assert count == 2
    assert preview.columns[:2] == ["ativo (atual)", "ativo (novo)"]
    assert [row[:2] for row in preview.rows] == [(1, 0), (1, 0)]

    transaction.record(transaction.run("UPDATE cliente SET ativo = 0 WHERE ativo = 1"))
    assert transaction.run("SELECT COUNT(*) FROM cliente WHERE ativo = 1").rows == [(0,)]  # sees its own change
    transaction.rollback()
    assert _count(path, "WHERE ativo = 1") == 2

    transaction = database.begin()
    transaction.record(transaction.run("DELETE FROM cliente WHERE id = 3"))
    assert transaction.affected == 1
    transaction.commit()
    assert _count(path) == 2
    database.dispose()


# --- interface ------------------------------------------------------------------------


async def _run_update(app: QueryDeckApp, pilot, sql: str) -> None:
    app.active_tab.editor.text = sql
    await pilot.press("f5")
    await pilot.pause(0.5)
    assert isinstance(app.screen, WritePreviewScreen)
    await pilot.press("enter")
    await pilot.pause(0.5)
    assert isinstance(app.screen, TransactionScreen)


@pytest.mark.asyncio
async def test_interface_rollback_leaves_data_untouched(clients: str) -> None:
    path = clients.removeprefix("sqlite:///")
    app = QueryDeckApp(clients, allow_write=True)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        await _run_update(app, pilot, "DELETE FROM cliente WHERE ativo = 1")
        await pilot.press("d")
        await pilot.pause(0.5)
        assert app.active_tab.transaction is None
    assert _count(path) == 3


@pytest.mark.asyncio
async def test_interface_commit_later_with_f8(clients: str) -> None:
    path = clients.removeprefix("sqlite:///")
    app = QueryDeckApp(clients, allow_write=True)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        await _run_update(app, pilot, "UPDATE cliente SET nome = 'X' WHERE id = 1")
        await pilot.press("escape")  # decide later
        await pilot.pause(0.3)
        tab = app.active_tab
        assert tab.transaction is not None and tab.transaction.affected == 1

        tab.editor.text = "SELECT nome FROM cliente WHERE id = 1"
        await pilot.press("f5")
        await pilot.pause(0.5)
        assert tab.last_result.rows == [("X",)]  # the same transaction sees it
        assert _count(path, "WHERE nome = 'X'") == 0  # not saved yet

        await pilot.press("f8")
        await pilot.pause(0.3)
        assert isinstance(app.screen, TransactionScreen)
        await pilot.press("c")
        await pilot.pause(0.5)
        assert tab.transaction is None
    assert _count(path, "WHERE nome = 'X'") == 1


@pytest.mark.asyncio
async def test_interface_cancel_runs_nothing(clients: str) -> None:
    path = clients.removeprefix("sqlite:///")
    app = QueryDeckApp(clients, allow_write=True)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = "DELETE FROM cliente"
        await pilot.press("f5")
        await pilot.pause(0.5)
        assert isinstance(app.screen, WritePreviewScreen)
        await pilot.press("escape")
        await pilot.pause(0.5)
        assert app.active_tab.transaction is None
    assert _count(path) == 3


@pytest.mark.asyncio
async def test_closing_the_app_undoes_pending_changes(clients: str) -> None:
    path = clients.removeprefix("sqlite:///")
    app = QueryDeckApp(clients, allow_write=True)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        await _run_update(app, pilot, "DELETE FROM cliente WHERE id = 2")
        await pilot.press("escape")
        await pilot.pause(0.3)
    assert _count(path) == 3
