import pytest

from querydeck.app import QueryDeckApp
from querydeck.database import Database
from querydeck.help import HelpScreen


def test_footer_shows_only_the_main_commands() -> None:
    shown = [binding.description for binding in QueryDeckApp.BINDINGS if binding.show]
    # COMMIT/ROLLBACK (F8) only appears while a transaction is open (check_action).
    assert shown == ["Executar", "COMMIT/ROLLBACK", "Exportar", "Ver comandos", "Sair"]


def test_sqlite_label_keeps_the_windows_path_readable() -> None:
    database = Database("sqlite:///E:/pasta/exemplo.db")
    assert database.safe_label == "sqlite:///E:/pasta/exemplo.db"
    database.dispose()


@pytest.mark.asyncio
async def test_f1_and_ctrl_o_open_and_close_the_command_list() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("f1")
        await pilot.pause()
        window = app.screen
        assert isinstance(window, HelpScreen)

        await pilot.press(*"exportar")
        await pilot.pause()
        assert {keys for _, keys, _ in window.matching_entries()} == {"Ctrl+E"}

        await pilot.press("ctrl+o")  # pressed again: closes
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)

        await pilot.press("ctrl+o")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)
