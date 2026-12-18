"""Markdown-Tabellen im Editor: erkennen, ausrichten, navigieren, umbauen.

Reine Textfunktionen. Eine Änderung wird als `Edit` beschrieben: welche
Zeilen ersetzt werden und wohin der Cursor danach kommt. Breiten zählen in
Terminalzellen, damit Umlaute, Emojis und asiatische Zeichen passen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rich.cells import cell_len

from .typing_aids import in_code_block

DELIMITER_CELL = re.compile(r"^:?-+:?$")
ALIGNS = ("", "left", "center", "right")
MAX_COLUMNS = 30
MAX_ROWS = 200


@dataclass
class Table:
    start: int  # Zeile der Kopfzeile im Dokument
    end: int  # erste Zeile nach der Tabelle
    indent: str
    header: list[str]
    aligns: list[str]
    body: list[list[str]] = field(default_factory=list)

    @property
    def width(self) -> int:
        return len(self.header)

    @property
    def rows(self) -> list[list[str]]:
        return [self.header, *self.body]

    def normalize(self) -> None:
        """Alle Zeilen gleich lang; fehlende Zellen werden leer ergänzt."""
        width = max(len(row) for row in [self.header, self.aligns, *self.body])
        for row in [self.header, self.aligns, *self.body]:
            row.extend([""] * (width - len(row)))


@dataclass(frozen=True)
class Edit:
    start: int  # erste ersetzte Zeile
    end: int  # erste nicht mehr ersetzte Zeile
    lines: list[str]
    cursor: tuple[int, int]
    select_to: int | None = None  # Spalte: markiert von cursor bis hier


# -- Zerlegen ------------------------------------------------------------------


def _pipes(line: str) -> list[int]:
    """Positionen der nicht maskierten `|`."""
    found, escaped = [], False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            found.append(index)
    return found


def is_row(line: str) -> bool:
    return bool(line.strip()) and bool(_pipes(line))


def split_row(line: str) -> list[str]:
    text = line.strip()
    pipes = _pipes(text)
    bounds = [-1, *pipes, len(text)]
    cells = [text[a + 1 : b].strip() for a, b in zip(bounds, bounds[1:])]
    if pipes and pipes[0] == 0:
        cells = cells[1:]
    if pipes and pipes[-1] == len(text) - 1:
        cells = cells[:-1]
    return cells


def _align(cell: str) -> str | None:
    cell = cell.replace(" ", "")
    if not DELIMITER_CELL.match(cell):
        return None
    left, right = cell.startswith(":"), cell.endswith(":")
    return "center" if left and right else "left" if left else "right" if right else ""


def find_table(lines: list[str], row: int) -> Table | None:
    """Die Tabelle, in der die Zeile liegt, sonst None."""
    if not (0 <= row < len(lines)) or not is_row(lines[row]):
        return None
    if in_code_block(lines[:row]):
        return None
    start = row
    while start > 0 and is_row(lines[start - 1]):
        start -= 1
    end = row + 1
    while end < len(lines) and is_row(lines[end]):
        end += 1
    # Die Kopfzeile ist die Zeile vor der ersten Trennzeile im Block.
    for head in range(start, min(end, row + 1)):
        if head + 1 >= end:
            break
        aligns = [_align(cell) for cell in split_row(lines[head + 1])]
        if aligns and None not in aligns:
            if row < head:
                return None
            line = lines[head]
            table = Table(
                start=head,
                end=end,
                indent=line[: len(line) - len(line.lstrip())],
                header=split_row(line),
                aligns=list(aligns),
                body=[split_row(lines[i]) for i in range(head + 2, end)],
            )
            table.normalize()
            return table
    return None


def cell_at(line: str, column: int) -> int:
    """Nummer der Zelle, in der die Spalte liegt."""
    text = line.lstrip()
    offset = len(line) - len(text)
    pipes = _pipes(text)
    before = sum(1 for p in pipes if p + offset < column)
    if pipes and pipes[0] == 0:
        before -= 1
    return max(before, 0)


# -- Zusammensetzen ------------------------------------------------------------


def _pad(text: str, width: int, align: str) -> str:
    gap = width - cell_len(text)
    if align == "right":
        return " " * gap + text
    if align == "center":
        return " " * (gap // 2) + text + " " * (gap - gap // 2)
    return text + " " * gap


def _delimiter(width: int, align: str) -> str:
    if align == "center":
        return ":" + "-" * (width - 2) + ":"
    if align == "left":
        return ":" + "-" * (width - 1)
    if align == "right":
        return "-" * (width - 1) + ":"
    return "-" * width


def render(table: Table) -> list[str]:
    widths = [
        max(3, *(cell_len(row[c]) for row in table.rows)) for c in range(table.width)
    ]

    def line(cells: list[str]) -> str:
        return f"{table.indent}| " + " | ".join(cells) + " |"

    out = [line([_pad(t, w, a) for t, w, a in zip(table.header, widths, table.aligns)])]
    out.append(line([_delimiter(w, a) for w, a in zip(widths, table.aligns)]))
    for row in table.body:
        out.append(line([_pad(t, w, a) for t, w, a in zip(row, widths, table.aligns)]))
    return out


def cell_span(line: str, index: int) -> tuple[int, int]:
    """(Anfang, Ende) des Inhalts der Zelle in einer gerenderten Zeile."""
    pipes = _pipes(line)
    left, right = pipes[index], pipes[index + 1]
    inner = line[left + 1 : right]
    start = left + 1 + (len(inner) - len(inner.lstrip()))
    end = left + 1 + len(inner.rstrip())
    if end < start:  # leere Zelle: Cursor hinter das Leerzeichen
        start = end = min(left + 2, right)
    return start, end


def _line_of(row: int) -> int:
    """Zeile innerhalb der Tabelle für eine Tabellenzeile (0 = Kopf)."""
    return 0 if row == 0 else row + 1


def _edit(table: Table, row: int, column: int, select: bool = True) -> Edit:
    lines = render(table)
    target = _line_of(row)
    start, end = cell_span(lines[target], column)
    return Edit(
        table.start,
        table.end,
        lines,
        (table.start + target, start),
        end if select and end > start else None,
    )


def _position(table: Table, row: int, column: int, line: str) -> tuple[int, int]:
    """(Tabellenzeile, Zelle) zur Cursorposition; die Trennzeile zählt zum Kopf."""
    index = max(row - table.start - 1, 0)
    return index, min(cell_at(line, column), table.width - 1)


# -- Aktionen ------------------------------------------------------------------


def step(lines: list[str], row: int, column: int, backwards: bool = False) -> Edit | None:
    """Tab / Shift+Tab: zur nächsten bzw. vorigen Zelle, am Ende neue Zeile."""
    table = find_table(lines, row)
    if table is None:
        return None
    r, c = _position(table, row, column, lines[row])
    if backwards:
        if c > 0:
            c -= 1
        elif r > 0:
            r, c = r - 1, table.width - 1
    elif c + 1 < table.width:
        c += 1
    else:
        r, c = r + 1, 0
        if r > len(table.body):
            table.body.append([""] * table.width)
    return _edit(table, r, c)


def format_at(lines: list[str], row: int, column: int) -> Edit | None:
    """Richtet die Tabelle aus; None, wenn keine da ist oder alles schon passt."""
    table = find_table(lines, row)
    if table is None:
        return None
    rendered = render(table)
    if rendered == lines[table.start : table.end]:
        return None
    r, c = _position(table, row, column, lines[row])
    return _edit(table, r, c, select=False)


OPERATIONS: list[tuple[str, str]] = [
    ("format", "Tabelle ausrichten"),
    ("row_below", "Zeile darunter einfügen"),
    ("row_above", "Zeile darüber einfügen"),
    ("row_delete", "Zeile löschen"),
    ("col_right", "Spalte rechts einfügen"),
    ("col_left", "Spalte links einfügen"),
    ("col_delete", "Spalte löschen"),
    ("col_move_left", "Spalte nach links schieben"),
    ("col_move_right", "Spalte nach rechts schieben"),
    ("align_left", "Spalte linksbündig"),
    ("align_center", "Spalte zentriert"),
    ("align_right", "Spalte rechtsbündig"),
    ("align_none", "Ausrichtung der Spalte entfernen"),
]


def apply(lines: list[str], row: int, column: int, operation: str) -> Edit | str:
    """Führt eine Aktion aus dem Menü aus; ein Text ist eine Meldung statt Änderung."""
    table = find_table(lines, row)
    if table is None:
        return "Der Cursor steht in keiner Tabelle."
    r, c = _position(table, row, column, lines[row])
    width = table.width

    if operation == "format":
        return _edit(table, r, c, select=False)
    if operation == "row_below":
        table.body.insert(r, [""] * width)
        return _edit(table, r + 1, c)
    if operation == "row_above":
        if r == 0:
            return "Über der Kopfzeile kann keine Zeile stehen."
        table.body.insert(r - 1, [""] * width)
        return _edit(table, r, c)
    if operation == "row_delete":
        if r == 0:
            return "Die Kopfzeile kann nicht gelöscht werden."
        del table.body[r - 1]
        return _edit(table, min(r, len(table.body)), c, select=False)
    if operation in ("col_right", "col_left"):
        if width >= MAX_COLUMNS:
            return f"Mehr als {MAX_COLUMNS} Spalten gehen nicht."
        at = c + 1 if operation == "col_right" else c
        for cells in [table.header, table.aligns, *table.body]:
            cells.insert(at, "")
        return _edit(table, r, at)
    if operation == "col_delete":
        if width == 1:
            return "Die letzte Spalte kann nicht gelöscht werden."
        for cells in [table.header, table.aligns, *table.body]:
            del cells[c]
        return _edit(table, r, min(c, width - 2), select=False)
    if operation in ("col_move_left", "col_move_right"):
        other = c - 1 if operation == "col_move_left" else c + 1
        if not 0 <= other < width:
            return "Die Spalte steht schon am Rand."
        for cells in [table.header, table.aligns, *table.body]:
            cells[c], cells[other] = cells[other], cells[c]
        return _edit(table, r, other, select=False)
    if operation.startswith("align_"):
        name = operation.removeprefix("align_")
        table.aligns[c] = "" if name == "none" else name
        return _edit(table, r, c, select=False)
    return f"Unbekannte Aktion: {operation}"


def parse_size(text: str) -> tuple[int, int] | None:
    """`3x4`, `3 4` oder `3×4` zu (Spalten, Zeilen); None bei Unsinn."""
    match = re.fullmatch(r"\s*(\d{1,3})\s*(?:[x×*,;]|\s)\s*(\d{1,3})\s*", text.lower())
    if match is None:
        return None
    columns, rows = int(match[1]), int(match[2])
    if not (1 <= columns <= MAX_COLUMNS and 1 <= rows <= MAX_ROWS):
        return None
    return columns, rows


def new_table(columns: int, rows: int) -> list[str]:
    table = Table(
        start=0,
        end=0,
        indent="",
        header=[f"Spalte {i + 1}" for i in range(columns)],
        aligns=[""] * columns,
        body=[[""] * columns for _ in range(rows)],
    )
    return render(table)


def insert_table(lines: list[str], row: int, columns: int, rows: int) -> Edit:
    """Fügt eine neue Tabelle ein, mit Leerzeilen davor und danach, wo nötig.

    In einer leeren Zeile ersetzt sie diese, sonst kommt sie darunter. Die
    erste Kopfzelle ist danach markiert.
    """
    block = new_table(columns, rows)
    current = lines[row]
    start, end = row, row + 1  # die aktuelle Zeile wird ersetzt …
    if current.strip():
        before = [current, ""]  # … und bleibt erhalten
    else:
        before = [""] if row > 0 and lines[row - 1].strip() else []
    following = lines[end] if end < len(lines) else ""
    after = [""] if following.strip() else []
    new = [*before, *block, *after]
    head = start + len(before)
    first, last = cell_span(block[0], 0)
    return Edit(start, end, new, (head, first), last)
