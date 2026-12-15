import sqlite3

import pytest
from textual.widgets import Input

from querydeck.app import QueryDeckApp
from querydeck.catalog import CatalogTree, TableDetailScreen, TableRef
from querydeck.database import Database


@pytest.fixture
def sample_db(tmp_path) -> str:
    path = tmp_path / "amostra.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE empresa (id INTEGER PRIMARY KEY, nome TEXT NOT NULL);
        CREATE TABLE cliente (
            id INTEGER PRIMARY KEY,
            nome TEXT NOT NULL,
            telefone TEXT,
            ativo INTEGER DEFAULT 1,
            empresa_id INTEGER REFERENCES empresa(id)
        );
        CREATE UNIQUE INDEX cliente_telefone ON cliente (telefone);
        """
    )
    connection.close()
    return f"sqlite:///{path}"


def test_describe_table(sample_db) -> None:
    database = Database(sample_db)
    columns = {column.name: column for column in database.describe_table("main", "cliente")}
    database.dispose()
    assert list(columns) == ["id", "nome", "telefone", "ativo", "empresa_id"]
    assert columns["id"].key == "PK"
    assert not columns["nome"].nullable
    assert columns["telefone"].key == "UNI"
    assert columns["ativo"].default == "1"
    assert columns["empresa_id"].references == "empresa.id"
    assert columns["empresa_id"].key == "FK"


def _table_node(app: QueryDeckApp, name: str):
    tree = app.query_one("#catalog", CatalogTree)
    for schema_node in tree.root.children:
        for node in schema_node.children:
            if isinstance(node.data, TableRef) and node.data.name == name:
                return tree, node
    raise AssertionError(f"tabela {name} não está no catálogo")


@pytest.mark.asyncio
async def test_expanding_a_table_lists_its_columns(sample_db) -> None:
    app = QueryDeckApp(sample_db)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        _, node = _table_node(app, "cliente")
        node.expand()
        await pilot.pause(0.3)
        assert [child.data.name for child in node.children] == ["id", "nome", "telefone", "ativo", "empresa_id"]


@pytest.mark.asyncio
async def test_enter_on_a_table_opens_the_column_window(sample_db) -> None:
    app = QueryDeckApp(sample_db)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        tree, node = _table_node(app, "cliente")
        tree.focus()
        tree.move_cursor(node)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause(0.3)

        window = app.screen
        assert isinstance(window, TableDetailScreen)
        assert len(window.visible_columns()) == 5

        await pilot.press("t", "e", "l")
        assert [column.name for column in window.visible_columns()] == ["telefone"]

        await pilot.press("escape")
        assert window.query_one("#table-detail-filter", Input).value == ""
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, TableDetailScreen)
