import pytest

from querydeck import history


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    """Keep tests from writing into the real ~/.local/share/querydeck history."""
    path = tmp_path / "history.json"
    monkeypatch.setattr(history, "HISTORY_FILE", path)
    return path
