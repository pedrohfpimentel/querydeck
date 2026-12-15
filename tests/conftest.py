import sqlite3

import pytest

from querydeck import history


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    """Keep tests from writing into the real ~/.local/share/querydeck history."""
    path = tmp_path / "history.json"
    monkeypatch.setattr(history, "HISTORY_FILE", path)
    return path


@pytest.fixture
def sample_db(tmp_path) -> str:
    """Small SQLite database with two tables, a foreign key and a unique index."""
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
