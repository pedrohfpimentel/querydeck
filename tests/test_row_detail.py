import pytest
from textual.widgets import Input

from querydeck.app import QueryDeckApp
from querydeck.row_detail import RowDetailScreen, format_detail_value

SQL = """
SELECT 1 AS id, 'Ada' AS nome, '(11) 9999-0000' AS telefone, '{"a": 1}' AS extra
UNION ALL
SELECT 2, 'Bob', NULL, ''
"""


def test_format_detail_value() -> None:
    assert format_detail_value(None).plain == "NULL"
    assert format_detail_value("").plain == '""'
    assert format_detail_value('{"a": 1}').plain == '{\n  "a": 1\n}'
    assert format_detail_value("{não é json").plain == "{não é json"
    assert format_detail_value(b"abc").plain == "<3 bytes>"


@pytest.mark.asyncio
async def test_enter_opens_row_sheet_and_navigates() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = SQL
        await pilot.press("f5")
        await pilot.pause(0.3)

        await pilot.press("enter")
        await pilot.pause()
        sheet = app.screen
        assert isinstance(sheet, RowDetailScreen)
        assert dict(sheet.visible_fields())["nome"] == "Ada"

        await pilot.press("down")
        assert dict(sheet.visible_fields())["nome"] == "Bob"

        await pilot.press("t", "e", "l")
        assert sheet.visible_fields() == [("telefone", None)]

        await pilot.press("escape")
        assert sheet.query_one("#detail-filter", Input).value == ""
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, RowDetailScreen)
        assert app.active_tab.table.cursor_row == 1
