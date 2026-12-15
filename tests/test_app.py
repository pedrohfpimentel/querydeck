import pytest

from querydeck.app import QueryDeckApp
from querydeck.tabs import QueryTab


@pytest.mark.asyncio
async def test_query_from_the_interface() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = "SELECT 42 AS resposta, NULL AS vazio"
        await pilot.press("f5")
        await pilot.pause(0.3)
        table = app.active_tab.table
        assert len(table.columns) == 2
        assert table.row_count == 1


@pytest.mark.asyncio
async def test_large_result_is_shown_in_batches_until_complete() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = (
            "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 5000) SELECT x FROM n"
        )
        await pilot.press("f5")
        await pilot.pause(1.0)
        assert app.active_tab.table.row_count == 5000


@pytest.mark.asyncio
async def test_each_tab_keeps_its_own_query_and_result() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        first = app.active_tab
        first.editor.text = "SELECT 1 AS a"
        await pilot.press("f5")
        await pilot.pause(0.3)

        await pilot.press("ctrl+t")
        await pilot.pause(0.3)
        second = app.active_tab
        assert second is not first
        second.editor.text = "SELECT 1 AS x, 2 AS y, 3 AS z"
        await pilot.press("f5")
        await pilot.pause(0.3)

        assert len(first.table.columns) == 1
        assert len(second.table.columns) == 3
        assert first.editor.text == "SELECT 1 AS a"

        await pilot.press("alt+left")
        await pilot.pause()
        assert app.active_tab is first


@pytest.mark.asyncio
async def test_close_tab_but_never_the_last_one() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("ctrl+t")
        await pilot.pause(0.3)
        assert len(app.query(QueryTab)) == 2

        await pilot.press("ctrl+w")
        await pilot.pause(0.3)
        assert len(app.query(QueryTab)) == 1

        await pilot.press("ctrl+w")
        await pilot.pause(0.3)
        assert len(app.query(QueryTab)) == 1
