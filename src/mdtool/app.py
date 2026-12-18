"""Textual-Oberfläche."""

from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

from textual import events, on, work
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    ContentSwitcher,
    DirectoryTree,
    Footer,
    Label,
    Markdown,
    TextArea,
    Tree,
)

from .dialogs import ChoiceDialog, FolderDialog, GitDialog, NameDialog, SearchDialog
from .gitsync import GitError, Repo, default_message
from .help import HelpDialog
from .mermaid import (
    SNIPPETS,
    ViewError,
    mark_diagrams,
    open_in_browser,
    snippet_block,
    write_page,
)
from .metadata import CHOICES, fields, set_field
from .store import (
    ConflictError,
    Document,
    Hit,
    Store,
    StoreError,
    TrashError,
    is_markdown,
)
from .tables import (
    OPERATIONS,
    Edit,
    apply,
    find_table,
    format_at,
    insert_table,
    parse_size,
    step,
)
from .templating import TemplateError, frontmatter
from .typing_aids import (
    as_code,
    first_heading,
    frontmatter_as_code,
    has_frontmatter,
    in_code_block,
    next_list_prefix,
    toggle_checkbox,
    touch_updated,
)

PREVIEW_LIMIT = 500_000  # Zeichen; größere Dateien würden die Vorschau blockieren


class FileTree(DirectoryTree):
    """Zeigt Ordner, Markdown-Dateien und auf Wunsch Verstecktes."""

    def __init__(self, store: Store, **kwargs) -> None:
        super().__init__(store.root, **kwargs)
        self.store = store

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [path for path in paths if self.store.visible(path)]

    async def reveal(self, path: Path) -> bool:
        """Lädt den Baum neu und setzt den Cursor auf den Pfad."""
        await self.reload()
        node = self.root
        try:
            parts = path.relative_to(self.store.root).parts
        except ValueError:
            return False
        current = self.store.root
        for index, part in enumerate(parts):
            current = current / part
            child = next(
                (c for c in node.children if c.data and c.data.path == current), None
            )
            if child is None:
                return False
            if index < len(parts) - 1 and not child.is_expanded:
                await self.reload_node(child)
            node = child
        # Zeilennummern entstehen erst beim Aufbau des Baums.
        self.call_after_refresh(self.move_cursor, node)
        return True


class Editor(TextArea):
    BINDINGS = [
        Binding("ctrl+s", "app.save", "Speichern", priority=True),
        Binding("escape", "app.finish_edit", "Fertig", priority=True),
        Binding("ctrl+t", "toggle_checkbox", "Checkbox"),
        Binding("ctrl+g", "app.insert_diagram", "Diagramm"),
        Binding("ctrl+o", "app.view", "Browser"),
        Binding("ctrl+l", "app.table_menu", "Tabelle"),
    ]

    @property
    def lines(self) -> list[str]:
        return self.text.split("\n")

    def apply_edit(self, edit: Edit) -> None:
        """Ersetzt Zeilen in einem Schritt (ein Rückgängig) und setzt den Cursor."""
        last = edit.end - 1
        if self.lines[edit.start : edit.end] != edit.lines:
            self.replace(
                "\n".join(edit.lines),
                (edit.start, 0),
                (last, len(self.document.get_line(last))),
                maintain_selection_offset=False,
            )
        self.move_cursor(edit.cursor)
        if edit.select_to is not None:
            self.move_cursor((edit.cursor[0], edit.select_to), select=True)

    def _table_key(self, event: events.Key) -> bool:
        """Tab / Shift+Tab in einer Tabelle: nächste bzw. vorige Zelle."""
        if event.key not in ("tab", "shift+tab"):
            return False
        start, end = self.selection
        if start[0] != end[0]:
            return False  # mehrzeilige Markierung: normal einrücken
        row, column = self.cursor_location
        edit = step(self.lines, row, column, backwards=event.key == "shift+tab")
        if edit is None:
            return False
        self.apply_edit(edit)
        return True

    def action_toggle_checkbox(self) -> None:
        """Schaltet die Checkbox in der Zeile oder in allen markierten Zeilen um."""
        start, end = sorted((self.selection.start, self.selection.end))
        last = end[0] - (1 if end[0] > start[0] and end[1] == 0 else 0)
        for row in range(start[0], last + 1):
            line = self.document.get_line(row)
            if not line.strip() and last > start[0]:
                continue  # in einer Markierung bleiben Leerzeilen leer
            new = toggle_checkbox(line)
            self.replace(
                new, (row, 0), (row, len(line)), maintain_selection_offset=True
            )
            if not line.strip():
                self.move_cursor((row, len(new)))

    async def _on_key(self, event: events.Key) -> None:
        # Textual ruft danach von selbst TextArea._on_key auf, außer bei
        # prevent_default().
        if self._table_key(event) or (self.selection.is_empty and self._assist(event)):
            event.stop()
            event.prevent_default()

    def _assist(self, event: events.Key) -> bool:
        row, column = self.cursor_location
        line = self.document.get_line(row)
        before, after = line[:column], line[column:]
        in_empty_pair = before.endswith("[") and after.startswith(" ]")
        char = event.character

        if event.key == "enter":
            return self._continue_list(row, column, line)
        if event.key == "backspace" and in_empty_pair:
            self._put("", column - 1, column + 2)
            return True
        if char == "[":
            # Cursor bleibt direkt hinter der Klammer.
            self._put("[ ]", column, column)
            self.move_cursor((row, column + 1))
            return True
        if in_empty_pair and char == "]":
            self.move_cursor((row, column + 2))
            return True
        if in_empty_pair and char == " ":
            self.move_cursor((row, column + 1))
            return True
        if in_empty_pair and char and event.is_printable:
            self._put(char, column, column + 1)  # ersetzt das Leerzeichen
            return True
        if char == "]" and after.startswith("]") and "[" in before:
            self.move_cursor((row, column + 1))
            return True
        return False

    def _put(self, text: str, start: int, end: int) -> None:
        row = self.cursor_location[0]
        self.replace(text, (row, start), (row, end), maintain_selection_offset=False)

    def _continue_list(self, row: int, column: int, line: str) -> bool:
        prefix = next_list_prefix(line, column)
        if prefix is None:
            return False
        if in_code_block([self.document.get_line(i) for i in range(row)]):
            return False
        if prefix:
            self._put("\n" + prefix, column, column)
        else:
            self._put("", 0, len(line))  # leerer Punkt: Liste beenden
        return True


class MdToolApp(App[None]):
    TITLE = "mdtool"
    ENABLE_COMMAND_PALETTE = False

    CSS = """
    #main { height: 1fr; }
    FileTree { width: 32%; min-width: 22; max-width: 50; border: round $primary; }
    FileTree:focus { border: round $accent; }
    #right { width: 1fr; border: round $primary; }
    #right:focus-within { border: round $accent; }
    #bar { height: 1; background: $panel; }
    #path { width: 1fr; height: 1; padding: 0 1; text-style: bold; }
    #git { width: auto; height: 1; padding: 0 1; color: $text-muted; }
    ContentSwitcher { height: 1fr; }
    Editor { border: none; height: 1fr; }
    Editor:focus { border: none; }
    ModalScreen { align: center middle; }
    .dialog {
        width: 70; max-width: 95%; height: auto; max-height: 90%;
        padding: 1 2; background: $surface; border: round $accent;
    }
    .dialog-title { width: 1fr; height: auto; margin-bottom: 1; }
    .dialog .hint { color: $text-muted; margin-top: 1; width: 1fr; }
    .dialog OptionList { height: auto; max-height: 14; }
    .search { width: 100; height: 90%; }
    .help { width: 90; height: 90%; }
    .help VerticalScroll { height: 1fr; }
    .search OptionList { height: 1fr; max-height: 100%; }
    .buttons { height: auto; }
    .buttons Button { margin-right: 1; min-width: 10; }
    """

    BINDINGS = [
        Binding("n", "new_file", "Neu"),
        Binding("o", "new_folder", "Ordner"),
        Binding("e", "edit", "Ändern"),
        Binding("E", "external_edit", "Extern", show=False),
        Binding("slash", "search", "Suche"),
        Binding("r", "rename", "Umbenennen"),
        Binding("m", "move", "Verschieben"),
        Binding("d", "delete", "Löschen"),
        Binding("g", "git", "Git", show=False),
        Binding("v", "view", "Browser", show=False),
        Binding("f", "frontmatter", "Frontmatter", show=False),
        Binding("s", "set_field('status')", "Status", show=False),
        Binding("p", "set_field('priority')", "Priorität", show=False),
        Binding("full_stop", "toggle_hidden", "Versteckte", show=False),
        Binding("f5", "refresh", "Neu laden", show=False),
        Binding("q", "quit", "Ende", show=False),
        Binding("h", "help", "Hilfe"),
        Binding("question_mark", "help", "Hilfe", show=False),
        Binding("f1", "help", "Hilfe", show=False),
    ]

    def __init__(self, store: Store, start: Path | None = None) -> None:
        super().__init__()
        self.store = store
        self.start = start
        self.shown: Path | None = None  # Datei in der Vorschau
        self.editing: Path | None = None
        self.document: Document | None = None
        self.saved_text = ""
        self.last_query = ""
        self.repo = Repo.find(store.root)

    # -- Aufbau --------------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Horizontal(id="main"):
            yield FileTree(self.store, id="tree")
            with Vertical(id="right"):
                with Horizontal(id="bar"):
                    yield Label("", id="path", markup=False)
                    yield Label("", id="git", markup=False)
                with ContentSwitcher(initial="preview"):
                    with VerticalScroll(id="preview"):
                        yield Markdown(id="markdown", open_links=False)
                    yield Editor(
                        id="editor", tab_behavior="indent", show_line_numbers=True
                    )
        yield Footer(compact=True, show_command_palette=False)

    async def on_mount(self) -> None:
        self.tree_view.focus()
        self.refresh_git()
        if self.start is not None:
            await self.tree_view.reveal(self.start)

    @property
    def tree_view(self) -> FileTree:
        return self.query_one(FileTree)

    @property
    def editor(self) -> Editor:
        return self.query_one(Editor)

    @property
    def dirty(self) -> bool:
        return self.editing is not None and self.editor.text != self.saved_text

    def fail(self, error: Exception | str) -> None:
        self.notify(str(error), severity="error", markup=False)

    def info(self, message: str) -> None:
        self.notify(message, markup=False)

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        blocked = {
            "new_file",
            "new_folder",
            "edit",
            "external_edit",
            "rename",
            "move",
            "delete",
            "refresh",
            "toggle_hidden",
            "search",
            "frontmatter",
            "set_field",
            "git",
        }
        return not (action in blocked and self.editing is not None)

    # -- Auswahl und Vorschau --------------------------------------------------

    @property
    def selected(self) -> Path:
        node = self.tree_view.cursor_node
        return node.data.path if node and node.data else self.store.root

    @property
    def selected_folder(self) -> Path:
        path = self.selected
        return path if path.is_dir() else path.parent

    def selected_file(self) -> Path | None:
        path = self.selected
        if path.is_dir():
            self.info("Bitte zuerst eine Datei auswählen.")
            return None
        return path

    def selected_entry(self) -> Path | None:
        path = self.selected
        if path == self.store.root:
            self.info("Der Basisordner selbst kann nicht verändert werden.")
            return None
        return path

    @on(Tree.NodeHighlighted)
    def _highlighted(self, event: Tree.NodeHighlighted) -> None:
        if event.node.data is not None and self.editing is None:
            self.show_preview(event.node.data.path)

    @on(DirectoryTree.FileSelected)
    def _file_selected(self) -> None:
        self.query_one("#preview").focus()

    @work(exclusive=True, group="preview")
    async def show_preview(self, path: Path) -> None:
        # Kurze Pause, damit schnelles Blättern nicht jede Datei rendert.
        await asyncio.sleep(0.05)
        self.query_one("#path", Label).update(self.store.rel(path))
        self.shown = None
        if path.is_dir():
            text = "*Ordner. Mit* `n` *legst du hier eine neue Datei an, mit* `o` *einen Ordner.*"
        else:
            try:
                text = (await asyncio.to_thread(self.store.read, path)).text
                self.shown = path
                if not text.strip():
                    text = "*Leere Datei. Mit* `e` *bearbeiten.*"
                elif len(text) > PREVIEW_LIMIT:
                    text = "*Zu groß für die Vorschau. Mit* `e` *bearbeiten.*"
                elif is_markdown(path):
                    text = mark_diagrams(frontmatter_as_code(text))[0]
                else:
                    text = as_code(text, path.suffix.lstrip("."))
            except StoreError as error:
                text = f"**Fehler:** {error}"
        await self.query_one("#markdown", Markdown).update(text)
        self.query_one("#preview").scroll_home(animate=False)

    @on(Markdown.LinkClicked)
    async def _link(self, event: Markdown.LinkClicked) -> None:
        href = event.href
        try:
            parts = urlsplit(href)
        except ValueError:
            return
        if parts.scheme in ("http", "https"):
            self.open_url(href)
            return
        if parts.scheme or parts.netloc:
            self.info(f"Link wird nicht unterstützt: {href}")
            return
        if not parts.path:
            event.markdown.goto_anchor(unquote(parts.fragment))
            return
        if self.shown is None:
            return
        target = Path(os.path.normpath(self.shown.parent / unquote(parts.path)))
        if not self.store.visible(target) or not await self.tree_view.reveal(target):
            self.info(f"Link-Ziel nicht gefunden: {href}")

    # -- Bearbeiten ------------------------------------------------------------

    def action_edit(self) -> None:
        path = self.selected_file()
        if path is not None:
            self._start_edit(path)

    def _start_edit(self, path: Path) -> bool:
        try:
            document = self.store.read(path)
        except StoreError as error:
            self.fail(error)
            return False
        self.workers.cancel_group(self, "preview")
        self.editor.load_text(document.text)
        # Der Editor kann seltene Sonderzeichen (z. B. Seitenvorschub) beim Laden
        # in Zeilenumbrüche wandeln; verglichen wird daher mit seinem Stand.
        self.saved_text = self.editor.text
        if self.saved_text != document.text:
            self.notify(
                "Die Datei enthält besondere Zeilentrenner. Beim Speichern werden "
                "sie zu normalen Zeilenumbrüchen.",
                severity="warning",
            )
        self.document = document
        self.editing = path
        self.tree_view.disabled = True
        self.query_one(ContentSwitcher).current = "editor"
        self.editor.focus()
        self._update_path()
        self.refresh_bindings()
        return True

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpDialog):
            self.push_screen(HelpDialog())

    def action_frontmatter(self) -> None:
        path = self.selected_file()
        if path is None:
            return
        if not is_markdown(path):
            self.info("Frontmatter gibt es nur bei Markdown-Dateien.")
            return
        try:
            text = self.store.read(path).text
        except StoreError as error:
            self.fail(error)
            return
        if has_frontmatter(text):
            self.info("Die Datei hat bereits Frontmatter.")
            return
        try:
            block = frontmatter(first_heading(text) or path.stem)
        except TemplateError as error:
            self.fail(error)
            return
        if not self._start_edit(path):
            return
        result = self.editor.replace(block, (0, 0), (0, 0))
        self.editor.move_cursor(result.end_location)
        self.editor.scroll_home(animate=False)
        self.info("Frontmatter eingefügt. Strg+S speichert, Esc fragt nach.")

    @work(exclusive=True, group="action")
    async def action_set_field(self, key: str) -> None:
        path = self.selected_file()
        if path is None:
            return
        if not is_markdown(path):
            self.info("Status und Priorität gibt es nur bei Markdown-Dateien.")
            return
        try:
            document = self.store.read(path)
        except StoreError as error:
            self.fail(error)
            return
        found = fields(document.text)
        if found is None:
            self.info("Die Datei hat kein Frontmatter. Mit f einfügen.")
            return
        current = (found.get(key) or [""])[0]
        choices = CHOICES[key]
        label = "Status" if key == "status" else "Priorität"
        value = await self.push_screen_wait(
            ChoiceDialog(
                f"{label} von {self.store.rel(path)}",
                [(choice, choice) for choice in choices],
                initial=current if current in choices else None,
            )
        )
        if value is None or value == current:
            return
        text = set_field(document.text, key, value)
        if text is None:
            return
        change = touch_updated(text, date.today())
        if change is not None:
            lines = text.split("\n")
            lines[change[0]] = change[2]
            text = "\n".join(lines)
        try:
            self.store.write(path, text, document)
        except StoreError as error:
            self.fail(error)
            return
        self.show_preview(path)
        self.refresh_git()
        self.info(f"{label}: {value}")

    @on(TextArea.Changed)
    def _update_path(self) -> None:
        if self.editing is not None:
            mark = " ● ungespeichert" if self.dirty else ""
            self.query_one("#path", Label).update(
                f"✎ {self.store.rel(self.editing)}{mark}"
            )

    async def _save(self) -> bool:
        """Speichert; bei einem Konflikt wird nachgefragt."""
        if self.editing is None or self.document is None:
            return True
        if self.editor.text == self.saved_text:
            return True
        if is_markdown(self.editing):
            row, column = self.editor.cursor_location
            table = format_at(self.editor.lines, row, column)
            if table is not None:
                self.editor.apply_edit(table)
            change = touch_updated(self.editor.text, date.today())
            if change is not None:
                row, old, new = change
                self.editor.replace(
                    new, (row, 0), (row, len(old)), maintain_selection_offset=True
                )
        text = self.editor.text
        try:
            try:
                document = self.store.write(self.editing, text, self.document)
            except ConflictError as error:
                choice = await self.push_screen_wait(
                    ChoiceDialog(
                        f"{error}\nMit deinem Stand überschreiben?",
                        [("cancel", "Abbrechen"), ("force", "Überschreiben")],
                        danger="force",
                    )
                )
                if choice != "force":
                    return False
                document = self.store.write(
                    self.editing, text, self.document, force=True
                )
        except StoreError as error:
            self.fail(error)
            return False
        self.document = document
        self.saved_text = text
        self._update_path()
        self.refresh_git()
        self.info("Gespeichert.")
        return True

    async def _resolve_changes(self) -> bool:
        """Fragt bei ungespeicherten Änderungen nach; False bedeutet Abbruch."""
        if not self.dirty:
            return True
        choice = await self.push_screen_wait(
            ChoiceDialog(
                "Es gibt ungespeicherte Änderungen.",
                [
                    ("save", "Speichern"),
                    ("discard", "Verwerfen"),
                    ("cancel", "Abbrechen"),
                ],
                danger="discard",
            )
        )
        if choice == "save":
            return await self._save()
        return choice == "discard"

    @work(exclusive=True, group="action")
    async def action_save(self) -> None:
        await self._save()

    @work(exclusive=True, group="action")
    async def action_finish_edit(self) -> None:
        if self.editing is None or not await self._resolve_changes():
            return
        path = self.editing
        self.editing = None
        self.document = None
        self.query_one(ContentSwitcher).current = "preview"
        self.tree_view.disabled = False
        self.tree_view.focus()
        self.refresh_bindings()
        await self._show(path)

    def action_external_edit(self) -> None:
        path = self.selected_file()
        if path is None:
            return
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
        try:
            command = [*shlex.split(editor), str(path)]
            with self.suspend():
                subprocess.run(command, check=False)
        except SuspendNotSupported:
            self.fail("Dieses Terminal unterstützt keinen externen Editor.")
        except (OSError, ValueError) as error:
            self.fail(f"Editor „{editor}“ konnte nicht gestartet werden: {error}")
        self.show_preview(path)
        self.refresh_git()

    # -- Mermaid und Browser ---------------------------------------------------

    @work(exclusive=True, group="view")
    async def action_view(self) -> None:
        """Zeigt die Datei samt Diagrammen im Browser, im Editor den aktuellen Stand."""
        if self.editing is not None:
            path, text = self.editing, self.editor.text
        else:
            path = self.selected_file()
            if path is None:
                return
            try:
                text = (await asyncio.to_thread(self.store.read, path)).text
            except StoreError as error:
                self.fail(error)
                return
        if not is_markdown(path):
            self.info("Die Browser-Ansicht gibt es nur für Markdown-Dateien.")
            return
        try:
            page = await asyncio.to_thread(
                write_page, text, path, self.store.rel(path)
            )
            await asyncio.to_thread(open_in_browser, page)
        except ViewError as error:
            self.fail(error)
            return
        self.info("Im Browser geöffnet.")

    @work(exclusive=True, group="action")
    async def action_insert_diagram(self) -> None:
        if self.editing is None:
            return
        row = self.editor.cursor_location[0]
        if in_code_block([self.editor.document.get_line(i) for i in range(row + 1)]):
            self.info("Der Cursor steht in einem Codeblock.")
            return
        index = await self.push_screen_wait(
            FolderDialog(
                "Mermaid-Diagramm einfügen",
                [f"{name}  ({label})" for name, label, _ in SNIPPETS],
                placeholder="Diagrammart filtern …",
            )
        )
        if index is None:
            return
        block = snippet_block(SNIPPETS[index][2], date.today().isoformat())
        line = self.editor.document.get_line(row)
        if line.strip():
            # Hinter der aktuellen Zeile, mit Leerzeile davor.
            start = end = (row, len(line))
            block = "\n\n" + block.rstrip("\n")
            first = row + 3
        else:
            start, end = (row, 0), (row, len(line))  # leere Zeile wird ersetzt
            first = row + 1
        self.editor.replace(block, start, end)
        self.editor.move_cursor((first, len(self.editor.document.get_line(first))))
        self.editor.focus()

    @work(exclusive=True, group="action")
    async def action_table_menu(self) -> None:
        """Tabellen-Menü; außerhalb einer Tabelle direkt eine neue anlegen."""
        if self.editing is None:
            return
        editor = self.editor
        lines = editor.lines
        row, column = editor.cursor_location
        if find_table(lines, row) is not None:
            index = await self.push_screen_wait(
                FolderDialog(
                    "Tabelle",
                    [label for _, label in OPERATIONS],
                    placeholder="Aktion filtern …",
                )
            )
            if index is None:
                return
            row, column = editor.cursor_location
            result = apply(editor.lines, row, column, OPERATIONS[index][0])
            if isinstance(result, str):
                self.info(result)
            else:
                editor.apply_edit(result)
            editor.focus()
            return
        if in_code_block(lines[: row + 1]):
            self.info("Der Cursor steht in einem Codeblock.")
            return
        size = None
        value = "3x3"
        while size is None:
            value = await self.push_screen_wait(
                NameDialog("Neue Tabelle: Spalten x Zeilen, z. B. 3x4", value)
            )
            if value is None:
                return
            size = parse_size(value)
            if size is None:
                self.info("Bitte z. B. 3x4 eingeben (bis 30 Spalten, 200 Zeilen).")
        row = editor.cursor_location[0]
        editor.apply_edit(insert_table(editor.lines, row, *size))
        editor.focus()

    # -- Dateien und Ordner ----------------------------------------------------

    async def _show(self, path: Path) -> None:
        await self.tree_view.reveal(path)
        self.show_preview(path)
        self.refresh_git()

    # -- Git -------------------------------------------------------------------

    @work(thread=True, exclusive=True, group="git-state")
    def refresh_git(self) -> None:
        """Zeigt Branch und offene Änderungen in der Kopfzeile."""
        if self.repo is None:
            return
        try:
            text = self.repo.state().summary
        except GitError:
            text = "⎇ ?"
        self.call_from_thread(self.query_one("#git", Label).update, text)

    @work(exclusive=True, group="action")
    async def action_git(self) -> None:
        if self.repo is None:
            self.info("Der Basisordner liegt in keinem Git-Repository.")
            return
        repo = self.repo
        try:
            state = await asyncio.to_thread(repo.state)
            repo.check(state, network=False)
        except GitError as error:
            self.fail(error)
            return
        info = [f"Branch {state.branch}"]
        info.append(f"Upstream {state.upstream}" if state.upstream else "kein Upstream")
        info.append(f"{state.changes} geänderte Einträge" if state.changes else "keine Änderungen")
        if state.ahead or state.behind:
            info.append(f"{state.ahead} voraus, {state.behind} zurück")
        where = self.store.root.name or str(self.store.root)
        if repo.top != self.store.root:
            where += f" (Teil von {repo.top})"
        choice = await self.push_screen_wait(
            GitDialog(f"Git: {where}", " · ".join(info), default_message())
        )
        if choice is None:
            return
        command, message = choice
        self.info("Git läuft …")
        try:
            if command == "sync":
                done = await asyncio.to_thread(repo.sync, message.strip())
                self.info("Git: " + ", ".join(done) + ".")
            else:
                await asyncio.to_thread(repo.fetch_only)
                self.info("Git: geholt.")
        except GitError as error:
            self.fail(error)
        path = self.selected
        await self._show(path if path.exists() else self.store.root)

    @work(exclusive=True, group="action")
    async def action_new_file(self) -> None:
        folder = self.selected_folder
        name = await self.push_screen_wait(
            NameDialog(f"Neue Datei in {self.store.rel(folder)}")
        )
        if name is None:
            return
        try:
            path = self.store.create_file(folder, name)
        except StoreError as error:
            self.fail(error)
            return
        await self._show(path)
        self.info(f"Angelegt: {self.store.rel(path)}")

    @work(exclusive=True, group="action")
    async def action_new_folder(self) -> None:
        folder = self.selected_folder
        name = await self.push_screen_wait(
            NameDialog(f"Neuer Ordner in {self.store.rel(folder)}")
        )
        if name is None:
            return
        try:
            path = self.store.create_folder(folder, name)
        except StoreError as error:
            self.fail(error)
            return
        await self._show(path)
        self.info(f"Angelegt: {self.store.rel(path)}")

    @work(exclusive=True, group="action")
    async def action_rename(self) -> None:
        path = self.selected_entry()
        if path is None:
            return
        name = await self.push_screen_wait(
            NameDialog(f"{self.store.rel(path)} umbenennen", path.name)
        )
        if name is None:
            return
        try:
            target = self.store.rename(path, name)
        except StoreError as error:
            self.fail(error)
            return
        await self._show(target)

    @work(exclusive=True, group="action")
    async def action_move(self) -> None:
        path = self.selected_entry()
        if path is None:
            return
        folders, truncated = await asyncio.to_thread(self.store.folders)
        # Der Ordner selbst, seine Unterordner und der jetzige Ort scheiden aus.
        folders = [
            f for f in folders if f != path.parent and not f.is_relative_to(path)
        ]
        if truncated:
            self.info("Sehr viele Ordner: Die Liste ist unvollständig.")
        if not folders:
            self.info("Es gibt keinen anderen Ordner.")
            return
        index = await self.push_screen_wait(
            FolderDialog(
                f"{self.store.rel(path)} verschieben nach …",
                [
                    ". (Basisordner)" if f == self.store.root else self.store.rel(f)
                    for f in folders
                ],
            )
        )
        if index is None:
            return
        try:
            target = self.store.move(path, folders[index])
        except StoreError as error:
            self.fail(error)
            return
        await self._show(target)
        self.info(f"Verschoben: {self.store.rel(target)}")

    @work(exclusive=True, group="action")
    async def action_delete(self) -> None:
        path = self.selected_entry()
        if path is None:
            return
        name = self.store.rel(path)
        if path.is_symlink():
            question = f"Link {name} entfernen? Das Ziel bleibt erhalten."
            label = "Link entfernen"
        else:
            question = f"{name} in den Papierkorb verschieben?"
            label = "In den Papierkorb"
            if path.is_dir():
                total, hidden = await asyncio.to_thread(self.store.count_contents, path)
                question += f"\nDer Ordner enthält {total} Einträge"
                question += f", davon {hidden} hier nicht sichtbare." if hidden else "."
        choice = await self.push_screen_wait(
            ChoiceDialog(
                question, [("cancel", "Abbrechen"), ("trash", label)], danger="trash"
            )
        )
        if choice != "trash":
            return
        try:
            try:
                self.store.trash(path)
            except TrashError as error:
                choice = await self.push_screen_wait(
                    ChoiceDialog(
                        f"{error}\n\n{name} stattdessen ENDGÜLTIG löschen?",
                        [("cancel", "Abbrechen"), ("delete", "Endgültig löschen")],
                        danger="delete",
                    )
                )
                if choice != "delete":
                    return
                self.store.delete(path)
        except StoreError as error:
            self.fail(error)
            return
        await self._show(path.parent)
        self.info(f"Gelöscht: {name}")

    @work(exclusive=True, group="action")
    async def action_refresh(self) -> None:
        path = self.selected
        await self._show(path if path.exists() else self.store.root)

    @work(exclusive=True, group="action")
    async def action_search(self) -> None:
        result = await self.push_screen_wait(
            SearchDialog(self.store.search, self._hit_label, self.last_query)
        )
        if result is None:
            return
        self.last_query, hit = result
        if not await self.tree_view.reveal(hit.path):
            self.fail(f"{self.store.rel(hit.path)} ist nicht mehr da.")
            return
        if hit.line is None:
            self.show_preview(hit.path)
        elif self._start_edit(hit.path):
            self.editor.move_cursor((hit.line, hit.column), center=True)
            self.editor.move_cursor(
                (hit.line, hit.column + len(self.last_query)), select=True
            )

    def _hit_label(self, hit: Hit) -> str:
        if hit.line is None:
            return f"▸ {hit.text}"
        text = hit.text.strip()
        start = max(0, hit.column - 30 - (len(hit.text) - len(hit.text.lstrip())))
        snippet = ("…" if start else "") + text[start : start + 90]
        return f"{self.store.rel(hit.path)}:{hit.line + 1}  {snippet}"

    @work(exclusive=True, group="action")
    async def action_toggle_hidden(self) -> None:
        path = self.selected
        self.store.show_hidden = not self.store.show_hidden
        state = "eingeblendet" if self.store.show_hidden else "ausgeblendet"
        await self._show(path if self.store.listed(path) else self.store.root)
        self.info(f"Versteckte Dateien {state}.")

    async def action_quit(self) -> None:
        # Bei offenem Dialog wird erst dieser beantwortet.
        if self.dirty and len(self.screen_stack) > 1:
            return
        self._quit()

    @work(exclusive=True, group="action")
    async def _quit(self) -> None:
        if await self._resolve_changes():
            self.exit()
