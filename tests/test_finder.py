import pytest

from querydeck.app import QueryDeckApp
from querydeck.catalog import CatalogFilter, CatalogTree
from querydeck.database import ColumnHit, ColumnInfo, Database
from querydeck.finder import ColumnJumpScreen, ColumnSearchScreen, match_columns, match_names

HITS = [
    ColumnHit("s", "acordo", "data_vencimento", "date"),
    ColumnHit("s", "cliente", "nome", "text", "nome completo"),
    ColumnHit("s", "cliente", "obs", "text", "vencimento antigo"),
    ColumnHit("s", "parcela", "vencimento", "date"),
]


def _names(hits):
    return [f"{hit.table}.{hit.column}" for hit in hits]


def test_match_columns_best_first() -> None:
    # Name starts with the term, then contains it, then only the comment matches.
    assert _names(match_columns(HITS, "venc")) == ["parcela.vencimento", "acordo.data_vencimento", "cliente.obs"]


def test_match_columns_by_table_and_empty_term() -> None:
    assert _names(match_columns(HITS, "cliente.")) == ["cliente.nome", "cliente.obs"]
    assert match_columns(HITS, "  ") == HITS
    assert match_columns(HITS, "xyz") == []


def test_match_names() -> None:
    names = [(0, "cliente_id"), (1, "nome"), (2, "id")]
    assert match_names(names, "id") == [(2, "id"), (0, "cliente_id")]


def test_column_index_reads_every_table(sample_db) -> None:
    database = Database(sample_db)
    hits = database.column_index(["main"])
    database.dispose()
    assert [(hit.table, hit.column) for hit in hits] == [
        ("cliente", "id"),
        ("cliente", "nome"),
        ("cliente", "telefone"),
        ("cliente", "ativo"),
        ("cliente", "empresa_id"),
        ("empresa", "id"),
        ("empresa", "nome"),
    ]


def _table_names(app: QueryDeckApp) -> list[str]:
    tree = app.query_one("#catalog", CatalogTree)
    return [node.data.name for schema_node in tree.root.children for node in schema_node.children]


@pytest.mark.asyncio
async def test_column_search_shows_the_column_in_the_catalog(sample_db) -> None:
    app = QueryDeckApp(sample_db)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("ctrl+f")
        await pilot.pause(0.5)
        window = app.screen
        assert isinstance(window, ColumnSearchScreen)

        await pilot.press(*"telefone")
        await pilot.pause()
        assert [(hit.table, hit.column) for hit in window.found] == [("cliente", "telefone")]

        await pilot.press("enter")
        await pilot.pause(0.5)
        assert not isinstance(app.screen, ColumnSearchScreen)
        tree = app.query_one("#catalog", CatalogTree)
        assert app.focused is tree
        assert isinstance(tree.cursor_node.data, ColumnInfo)
        assert tree.cursor_node.data.name == "telefone"


@pytest.mark.asyncio
async def test_catalog_filter(sample_db) -> None:
    app = QueryDeckApp(sample_db)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        assert _table_names(app) == ["cliente", "empresa"]

        await pilot.press("ctrl+b")  # catalog already visible: focus its filter
        assert isinstance(app.focused, CatalogFilter)
        await pilot.press(*"emp")
        await pilot.pause()
        assert _table_names(app) == ["empresa"]

        await pilot.press("escape")
        await pilot.pause()
        assert _table_names(app) == ["cliente", "empresa"]

        await pilot.press("ctrl+b")  # pressed inside the catalog: hide it
        assert not app.query_one("#catalog-panel").display


@pytest.mark.asyncio
async def test_jump_to_a_result_column() -> None:
    app = QueryDeckApp("sqlite:///:memory:")
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.pause(0.3)
        columns = ", ".join(f"'{'x' * 20}' AS coluna_{number}" for number in range(1, 11))
        app.active_tab.editor.text = f"SELECT {columns}"
        await pilot.press("f5")
        await pilot.pause(0.3)
        table = app.active_tab.table
        assert table.scroll_x == 0

        await pilot.press("ctrl+g")
        await pilot.pause()
        assert isinstance(app.screen, ColumnJumpScreen)
        await pilot.press(*"coluna_9")
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert not isinstance(app.screen, ColumnJumpScreen)
        assert table.scroll_x > 0
