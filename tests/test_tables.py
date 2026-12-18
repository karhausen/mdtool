"""Tests für das Tabellen-Tool."""

import asyncio

import pytest

from mdtool.app import MdToolApp
from mdtool.store import Store
from mdtool.tables import (
    apply,
    cell_at,
    find_table,
    format_at,
    insert_table,
    parse_size,
    render,
    split_row,
    step,
)

MESSY = [
    "Text davor",
    "",
    "|Name|Wert|",
    "|-|--:|",
    "|Äpfel|3|",
    "| Birne 🍐 | 12 |",
    "",
    "Text danach",
]

TIDY = [
    "| Name     | Wert |",
    "| -------- | ---: |",
    "| Äpfel    |    3 |",
    "| Birne 🍐 |   12 |",
]


def apply_edit(lines, edit):
    return lines[: edit.start] + edit.lines + lines[edit.end :]


# -- Erkennen ------------------------------------------------------------------


@pytest.mark.parametrize(
    "line, cells",
    [
        ("| a | b |", ["a", "b"]),
        ("a | b", ["a", "b"]),
        ("| a \\| b | `c` |", ["a \\| b", "`c`"]),
        ("|  | x |", ["", "x"]),
    ],
)
def test_split_row(line, cells):
    assert split_row(line) == cells


def test_find_table():
    for row in (2, 3, 5):
        table = find_table(MESSY, row)
        assert table is not None
        assert (table.start, table.end) == (2, 6)
        assert table.header == ["Name", "Wert"] and table.aligns == ["", "right"]
    assert find_table(MESSY, 0) is None and find_table(MESSY, 6) is None


@pytest.mark.parametrize(
    "lines",
    [
        ["| a | b |", "| c | d |"],  # keine Trennzeile
        ["```", "| a | b |", "|---|---|", "```"],  # im Codeblock
    ],
)
def test_no_table(lines):
    assert all(find_table(lines, row) is None for row in range(len(lines)))


def test_uneven_rows_are_filled():
    table = find_table(["| a |", "|---|", "| 1 | 2 | 3 |"], 0)
    assert table.header == ["a", "", ""] and table.body == [["1", "2", "3"]]


def test_cell_at():
    line = "| Name | Wert |"
    # Spalte 7 liegt direkt vor dem Trennstrich, gehört also noch zu Zelle 0.
    assert [cell_at(line, c) for c in (0, 2, 7, 8, 14)] == [0, 0, 0, 1, 1]
    assert cell_at("a | b", 4) == 1


# -- Ausrichten ----------------------------------------------------------------


def test_render_aligns_by_display_width():
    assert render(find_table(MESSY, 2)) == TIDY


def test_render_center_and_indent():
    lines = ["  |a|bb|", "  |:-:|:--|", "  |x|y|"]
    assert render(find_table(lines, 0)) == [
        "  |  a  | bb  |",
        "  | :-: | :-- |",
        "  |  x  | y   |",
    ]


def test_format_at_keeps_cell_and_skips_tidy_tables():
    edit = format_at(MESSY, 4, 7)  # in "3"
    assert edit.lines == TIDY and edit.cursor == (4, 16) and edit.select_to is None
    assert format_at(TIDY, 0, 0) is None
    assert format_at(MESSY, 0, 0) is None


# -- Tab -----------------------------------------------------------------------


def test_tab_moves_through_cells_and_adds_row():
    edit = step(TIDY, 0, 2)  # Name -> Wert
    assert edit.cursor == (0, 13) and edit.select_to == 17
    edit = step(TIDY, 1, 3)  # Trennzeile zählt zum Kopf -> Wert
    assert edit.cursor == (0, 13)
    edit = step(TIDY, 0, 15)  # Wert -> Äpfel
    assert edit.cursor == (2, 2) and edit.select_to == 7
    edit = step(TIDY, 3, 15)  # letzte Zelle -> neue Zeile
    assert len(edit.lines) == 5 and edit.lines[4] == "|          |      |"
    assert edit.cursor == (4, 2) and edit.select_to is None


def test_shift_tab_moves_back():
    assert step(TIDY, 2, 2, backwards=True).cursor == (0, 13)
    assert step(TIDY, 0, 2, backwards=True).cursor == (0, 2)
    assert step(["kein", "Text"], 0, 0) is None


# -- Menü ----------------------------------------------------------------------


def run(op, row=2, column=2):
    result = apply(TIDY, row, column, op)
    assert not isinstance(result, str), result
    return apply_edit(TIDY, result), result


def test_rows():
    lines, edit = run("row_below")
    assert lines[3].strip("| ") == "" and len(lines) == 5 and edit.cursor[0] == 3
    lines, _ = run("row_above")
    assert lines[2].strip("| ") == "" and lines[3].startswith("| Äpfel")
    lines, _ = run("row_delete")
    assert len(lines) == 3 and "Äpfel" not in "".join(lines)
    lines, edit = run("row_below", row=0)  # in der Kopfzeile: erste Datenzeile
    assert lines[2].strip("| ") == "" and edit.cursor[0] == 2
    assert apply(TIDY, 0, 2, "row_delete") == "Die Kopfzeile kann nicht gelöscht werden."
    assert apply(TIDY, 1, 2, "row_above") == "Über der Kopfzeile kann keine Zeile stehen."


def test_columns():
    lines, _ = run("col_right")
    assert split_row(lines[0]) == ["Name", "", "Wert"]
    assert lines[1] == "| -------- | --- | ---: |"
    lines, _ = run("col_left", column=15)
    assert split_row(lines[0]) == ["Name", "", "Wert"]
    lines, _ = run("col_delete")
    assert lines == ["| Wert |", "| ---: |", "|    3 |", "|   12 |"]
    lines, edit = run("col_move_right")
    assert split_row(lines[2]) == ["3", "Äpfel"] and edit.cursor == (2, 9)
    assert apply(TIDY, 2, 2, "col_move_left") == "Die Spalte steht schon am Rand."
    one = ["| a |", "|---|"]
    assert apply(one, 0, 2, "col_delete") == "Die letzte Spalte kann nicht gelöscht werden."


def test_alignment():
    lines, _ = run("align_center")
    assert lines[1] == "| :------: | ---: |" and lines[2] == "|  Äpfel   |    3 |"
    lines, _ = run("align_none", column=15)
    assert lines[1] == "| -------- | ---- |" and lines[2] == "| Äpfel    | 3    |"


def test_outside_table():
    assert apply(["Text"], 0, 0, "format") == "Der Cursor steht in keiner Tabelle."


# -- Neue Tabelle --------------------------------------------------------------


@pytest.mark.parametrize(
    "text, size",
    [("3x4", (3, 4)), (" 2 × 1 ", (2, 1)), ("5 2", (5, 2)), ("0x2", None),
     ("31x1", None), ("abc", None), ("3", None)],
)
def test_parse_size(text, size):
    assert parse_size(text) == size


def test_insert_table_with_blank_lines():
    lines = ["Absatz", "weiter"]
    edit = insert_table(lines, 0, 2, 1)
    result = apply_edit(lines, edit)
    assert result == [
        "Absatz",
        "",
        "| Spalte 1 | Spalte 2 |",
        "| -------- | -------- |",
        "|          |          |",
        "",
        "weiter",
    ]
    assert edit.cursor == (2, 2) and edit.select_to == 10


def test_insert_table_replaces_empty_line():
    lines = ["# Titel", "", "", "Text"]
    result = apply_edit(lines, insert_table(lines, 2, 1, 1))
    assert result == ["# Titel", "", "| Spalte 1 |", "| -------- |", "|          |", "", "Text"]
    lines = ["# Titel", ""]
    result = apply_edit(lines, insert_table(lines, 1, 1, 1))
    assert result == ["# Titel", "", "| Spalte 1 |", "| -------- |", "|          |"]


# -- Oberfläche ----------------------------------------------------------------


def run_app(tmp_path, text, steps):
    root = tmp_path / "n"
    root.mkdir()
    note = root / "a.md"
    note.write_text(text)

    async def go():
        app = MdToolApp(Store(root.resolve()), start=note.resolve())
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.pause(0.2)
            await steps(app, pilot)

    asyncio.run(go())
    return note


async def press(pilot, *keys):
    await pilot.press(*keys)
    await pilot.pause(0.1)
    await pilot.pause()


def test_ctrl_l_creates_table_and_tab_fills_it(tmp_path):
    async def steps(app, pilot):
        await press(pilot, "e")
        await press(pilot, "ctrl+l")
        app.screen.query_one("Input").value = "2x1"
        await press(pilot, "enter")
        editor = app.editor
        assert editor.selected_text == "Spalte 1"
        await press(pilot, *"Name", "tab", *"Wert", "tab", *"Äpfel", "tab", "3", "tab")
        assert editor.lines == [
            "| Name  | Wert |",
            "| ----- | ---- |",
            "| Äpfel | 3    |",
            "|       |      |",
        ]
        assert app.focused is editor
        await press(pilot, "shift+tab")
        assert editor.cursor_location[0] == 2 and editor.selected_text == "3"
        await press(pilot, "ctrl+s")

    note = run_app(tmp_path, "", steps)
    assert note.read_text().startswith("| Name  | Wert |\n")


def test_ctrl_l_menu_and_save_formats(tmp_path):
    async def steps(app, pilot):
        await press(pilot, "e")
        editor = app.editor
        editor.move_cursor((2, 2))
        await press(pilot, "ctrl+l")
        app.screen.query_one("Input").value = "rechtsbündig"
        await press(pilot, "enter")
        assert editor.lines[1] == "| --: | --- |"
        editor.move_cursor((2, editor.lines[2].rindex("2") + 1))
        editor.insert("lang")
        await press(pilot, "ctrl+s")

    note = run_app(tmp_path, "|a|b|\n|-|-|\n|1|2|\n", steps)
    assert note.read_text() == "|   a | b     |\n| --: | ----- |\n|   1 | 2lang |\n"


def test_tab_outside_table_still_indents(tmp_path):
    async def steps(app, pilot):
        await press(pilot, "e")
        await press(pilot, "tab")
        assert app.editor.lines[0].startswith((" ", "\t")) and app.focused is app.editor

    run_app(tmp_path, "Text\n", steps)
