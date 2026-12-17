import json
from datetime import datetime
from decimal import Decimal

import pytest

from querydeck.app import QueryDeckApp
from querydeck.database import QueryResult
from querydeck.export import ExportScreen, row_to_json, save_export, to_csv, to_json, to_markdown, unique_keys
from querydeck.row_detail import RowDetailScreen

COLUMNS = ["id", "valor", "nome", "id"]
ROWS = [
    (1, Decimal("1234.56"), 'Ada; "a"', 10),
    (2, None, "linha\nnova | x", 20),
]


def test_csv_for_excel_in_portuguese() -> None:
    lines = to_csv(COLUMNS, ROWS, excel_ptbr=True).split("\r\n")
    assert lines[0] == "id;valor;nome;id"
    assert lines[1] == '1;1234,56;"Ada; ""a""";10'
    assert lines[2] == '2;;"linha\nnova | x";20'


def test_standard_csv() -> None:
    lines = to_csv(COLUMNS, ROWS, excel_ptbr=False).split("\r\n")
    assert lines[0] == "id,valor,nome,id"
    assert lines[1] == '1,1234.56,"Ada; ""a""",10'


def test_json_keeps_repeated_column_names() -> None:
    data = json.loads(to_json(COLUMNS, ROWS))
    assert data[0] == {"id": 1, "valor": 1234.56, "nome": 'Ada; "a"', "id_2": 10}
    assert data[1]["valor"] is None
    assert json.loads(row_to_json(COLUMNS, ROWS[1]))["nome"] == "linha\nnova | x"
    assert unique_keys(["id", "id", "id_2"]) == ["id", "id_2", "id_2_2"]


def test_markdown_evidence() -> None:
    result = QueryResult(
        COLUMNS,
        ROWS,
        12.3,
        sql="SELECT *\nFROM t\n",
        database="root@localhost/loja",
        executed_at=datetime(2026, 12, 15, 14, 32, 5),
    )
    text = to_markdown(result)
    assert "- **Banco:** `root@localhost/loja`" in text
    assert "- **Executada em:** 15/12/2026 14:32:05" in text
    assert "- **Resultado:** 2 linha(s) • 12.3 ms" in text
    assert "```sql\nSELECT *\nFROM t\n```" in text
    assert "| id | valor | nome | id |\n| --: | --: | --- | --: |" in text
    assert "| 2 | NULL | linha<br>nova \\| x | 20 |" in text


def test_markdown_shows_a_sample_of_big_results() -> None:
    result = QueryResult(["n"], [(number,) for number in range(60)], 1.0, sql="SELECT n")
    text = to_markdown(result, max_rows=50)
    assert "| 49 |" in text
    assert "| 50 |" not in text
    assert "_Mostrando 50 de 60 linhas._" in text


def test_markdown_for_a_command_without_table() -> None:
    result = QueryResult([], [], 3.0, affected=4, sql="UPDATE t SET x = 1")
    text = to_markdown(result)
    assert "comando executado, 4 linha(s) afetada(s)" in text
    assert "|" not in text


def test_save_export_never_overwrites(tmp_path) -> None:
    now = datetime(2026, 12, 15, 14, 32, 5)
    first = save_export("a", tmp_path / "exp", "csv", now=now)
    second = save_export("b", tmp_path / "exp", "csv", now=now)
    assert first.name == "2026-12-15_143205.csv"
    assert second.name == "2026-12-15_143205_2.csv"
    assert first.read_text(encoding="utf-8") == "a"
    assert second.read_text(encoding="utf-8") == "b"


def test_save_export_keeps_line_endings_and_bom(tmp_path) -> None:
    plain = save_export("a\r\nb\n", tmp_path, "txt")
    assert plain.read_bytes() == b"a\r\nb\n"
    excel = save_export("ç", tmp_path, "csv", encoding="utf-8-sig")
    assert excel.read_bytes() == "﻿ç".encode("utf-8")


def _exported(directory, pattern: str):
    files = sorted(directory.glob(pattern))
    assert len(files) == 1, files
    return files[0]


@pytest.mark.asyncio
async def test_ctrl_e_exports_the_result(tmp_path) -> None:
    app = QueryDeckApp("sqlite:///:memory:", export_dir=str(tmp_path / "exp"))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = "SELECT 1 AS id, 'Ada' AS nome"
        await pilot.press("f5")
        await pilot.pause(0.3)

        await pilot.press("ctrl+e")
        await pilot.pause()
        assert isinstance(app.screen, ExportScreen)
        await pilot.press("3")  # Resultado em JSON
        await pilot.pause(0.5)
        assert not isinstance(app.screen, ExportScreen)

    exported = _exported(tmp_path / "exp", "*.json")
    assert json.loads(exported.read_text(encoding="utf-8")) == [{"id": 1, "nome": "Ada"}]


@pytest.mark.asyncio
async def test_ctrl_e_in_the_row_sheet_exports_that_row(tmp_path) -> None:
    app = QueryDeckApp("sqlite:///:memory:", export_dir=str(tmp_path / "exp"))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = "SELECT 1 AS id UNION ALL SELECT 2"
        await pilot.press("f5")
        await pilot.pause(0.3)

        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, RowDetailScreen)
        await pilot.press("down")
        await pilot.press("ctrl+e")
        await pilot.pause(0.5)
        assert isinstance(app.screen, RowDetailScreen)  # the sheet stays open

    exported = _exported(tmp_path / "exp", "*.json")
    assert json.loads(exported.read_text(encoding="utf-8")) == {"id": 2}


@pytest.mark.asyncio
async def test_evidence_of_a_command_without_table(tmp_path) -> None:
    app = QueryDeckApp("sqlite:///:memory:", allow_write=True, export_dir=str(tmp_path / "exp"))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.active_tab.editor.text = "CREATE TABLE t (x INTEGER)"
        await pilot.press("f5")
        await pilot.pause(0.3)
        await pilot.press("enter")  # confirm in the preview window
        await pilot.pause(0.3)
        await pilot.press("c")  # COMMIT
        await pilot.pause(0.3)

        await pilot.press("ctrl+e")
        await pilot.pause()
        await pilot.press("1")  # CSV is disabled: nothing happens
        await pilot.pause()
        assert isinstance(app.screen, ExportScreen)
        await pilot.press("5")  # Evidência em Markdown
        await pilot.pause(0.5)

    exported = _exported(tmp_path / "exp", "*.md")
    assert "CREATE TABLE t (x INTEGER)" in exported.read_text(encoding="utf-8")
    assert not list((tmp_path / "exp").glob("*.csv"))
