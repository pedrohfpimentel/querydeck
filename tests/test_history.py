import stat
import sys
from datetime import datetime

import pytest

from querydeck.app import QueryDeckApp
from querydeck.history import HistoryEntry, HistoryScreen, QueryHistory, format_when


def test_newest_first_without_duplicates_and_limited(tmp_path) -> None:
    history = QueryHistory(tmp_path / "h.json", limit=3)
    for sql in ["SELECT 1", "SELECT 2", "SELECT 1", "SELECT 3", "SELECT 4"]:
        history.add(HistoryEntry(sql, "banco"))
    assert [entry.sql for entry in history.load()] == ["SELECT 4", "SELECT 3", "SELECT 1"]


@pytest.mark.skipif(sys.platform == "win32", reason="o Windows não tem permissões Unix (0600)")
def test_file_is_private(tmp_path) -> None:
    path = tmp_path / "h.json"
    QueryHistory(path).add(HistoryEntry("SELECT 1", "banco"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_damaged_file_is_ignored(tmp_path) -> None:
    path = tmp_path / "h.json"
    path.write_text("{isso não é json")
    assert QueryHistory(path).load() == []


def test_format_when() -> None:
    now = datetime(2026, 12, 11, 18, 0)
    assert format_when("2026-12-11T14:32:00", now) == "hoje 14:32"
    assert format_when("2026-12-10T09:05:00", now) == "ontem 09:05"
    assert format_when("2026-12-01T16:00:00", now) == "01/12 16:00"


@pytest.mark.asyncio
async def test_queries_are_recorded_and_can_be_reused(isolated_history) -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        editor = app.active_tab.editor
        for sql in ["SELECT 1 AS um", "SELECT 2 AS dois", "SELECT * FROM tabela_que_nao_existe"]:
            editor.text = sql
            await pilot.press("f5")
            await pilot.pause(0.3)

        entries = QueryHistory(isolated_history).load()
        assert [entry.sql for entry in entries] == [
            "SELECT * FROM tabela_que_nao_existe",
            "SELECT 2 AS dois",
            "SELECT 1 AS um",
        ]
        assert entries[0].error
        assert entries[1].rows == 1

        editor.text = ""
        editor.focus()
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert isinstance(app.screen, HistoryScreen)

        await pilot.press("d", "o", "i", "s")
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, HistoryScreen)
        assert editor.text == "SELECT 2 AS dois"
