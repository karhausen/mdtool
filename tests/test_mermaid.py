"""Tests für Mermaid: Hinweis, Vorlagen, HTML-Seite, Browser-Befehl."""

import asyncio
from pathlib import Path

import pytest

from mdtool import app as app_module
from mdtool import mermaid
from mdtool.app import MdToolApp
from mdtool.mermaid import (
    HINT,
    SNIPPETS,
    mark_diagrams,
    open_command,
    snippet_block,
    to_html,
    write_page,
)
from mdtool.store import Store

DIAGRAM = "```mermaid\nflowchart TD\n  A --> B\n```"


# -- Hinweis in der Vorschau ---------------------------------------------------


def test_mark_diagrams_adds_hint_before_each_block():
    text = f"# Titel\n\n{DIAGRAM}\n\nText\n\n~~~ Mermaid\npie\n~~~\n"
    marked, count = mark_diagrams(text)
    assert count == 2
    lines = marked.split("\n")
    assert lines[2:5] == [HINT, "", "```mermaid"]
    assert lines.count(HINT) == 2


@pytest.mark.parametrize(
    "text",
    [
        "```python\nprint(1)\n```\n",
        "````\n```mermaid\nnicht echt\n```\n````\n",  # in einem anderen Block
        "Text mit ```mermaid``` inline\n",
    ],
)
def test_mark_diagrams_ignores_other_code(text):
    assert mark_diagrams(text) == (text, 0)


def test_snippets_are_complete_blocks():
    for name, label, content in SNIPPETS:
        block = snippet_block(content, "2026-12-17")
        assert block.startswith(f"```mermaid\n{name}")
        assert block.endswith("\n```\n") and "{date}" not in block
        assert label
    gantt = next(c for n, _, c in SNIPPETS if n == "gantt")
    assert "2026-12-17" in snippet_block(gantt, "2026-12-17")


# -- HTML ----------------------------------------------------------------------


def test_to_html_renders_diagrams_and_markdown():
    text = (
        "---\ntitle: a\n---\n# Überschrift\n\n"
        "```mermaid\nflowchart TD\n  A -->|<ja>| B\n```\n\n| x | y |\n|---|---|\n| 1 | 2 |\n"
    )
    page = to_html(text, "ordner/a.md", "file:///n/ordner/", "file:///c/m.js")
    assert '<pre class="mermaid">flowchart TD\n  A --&gt;|&lt;ja&gt;| B\n</pre>' in page
    assert "<h1>Überschrift</h1>" in page and "<table>" in page
    assert 'class="language-yaml"' in page  # Frontmatter als Codeblock
    assert '<base href="file:///n/ordner/">' in page
    assert '<script src="file:///c/m.js">' in page
    assert "<title>a.md</title>" in page


def test_write_page_uses_cache_and_bundled_script(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(mermaid, "is_wsl", lambda: False)
    note = tmp_path / "notizen" / "plan.md"
    note.parent.mkdir()
    page = write_page(DIAGRAM, note, "plan.md")
    folder = tmp_path / "cache" / "mdtool" / "browser"
    assert page.parent == folder and page.suffix == ".html"
    script = folder / f"mermaid-{mermaid.MERMAID_VERSION}.min.js"
    assert script.stat().st_size > 1_000_000
    html = page.read_text()
    assert script.as_uri() in html and note.parent.as_uri() + "/" in html
    assert not list(note.parent.iterdir())  # im Notizordner entsteht nichts
    # Zweiter Aufruf: gleiche Seite, Skript wird nicht neu geschrieben
    mtime = script.stat().st_mtime_ns
    assert write_page("neu", note, "plan.md") == page
    assert script.stat().st_mtime_ns == mtime
    assert "neu" in page.read_text()


def test_bundled_mermaid_version_matches():
    data = mermaid.files("mdtool").joinpath("assets", "mermaid.min.js").read_text()
    assert 'globalThis["mermaid"]' in data
    assert mermaid.MERMAID_VERSION in data


# -- Browser-Befehl ------------------------------------------------------------


def which(*available):
    return lambda name: f"/usr/bin/{name}" if name in available else None


def test_open_command_per_platform(monkeypatch):
    page = Path("/c/p.html")
    assert open_command(page, "darwin", False, which()) == ["open", "/c/p.html"]
    assert open_command(page, "linux", False, which("xdg-open")) == [
        "xdg-open", "/c/p.html"
    ]
    assert open_command(page, "linux", True, which("wslview", "xdg-open")) == [
        "wslview", "/c/p.html"
    ]
    monkeypatch.setattr(mermaid, "_windows_path", lambda p: r"\\wsl.localhost\D\c\p.html")
    assert open_command(page, "linux", True, which("explorer.exe")) == [
        "explorer.exe", r"\\wsl.localhost\D\c\p.html"
    ]
    assert open_command(page, "linux", False, which()) is None


def test_file_url_under_wsl(monkeypatch):
    monkeypatch.setattr(
        mermaid, "_windows_path", lambda p: r"\\wsl.localhost\Debian\home\a b"
    )
    assert mermaid.file_url(Path("/home/a b"), wsl=True) == (
        "file://wsl.localhost/Debian/home/a%20b"
    )
    assert mermaid.windows_url(r"C:\Users\a b\x.html") == "file:///C:/Users/a%20b/x.html"


# -- Oberfläche ----------------------------------------------------------------


def run_app(root, start, steps):
    async def run():
        app = MdToolApp(Store(root), start=start)
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.pause(0.2)
            await steps(app, pilot)

    asyncio.run(run())


async def press(pilot, *keys):
    await pilot.press(*keys)
    await pilot.pause(0.2)
    await pilot.pause()


@pytest.fixture
def opened(monkeypatch, tmp_path):
    """Fängt das Öffnen im Browser ab und merkt sich die Seiten."""
    pages = []
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(mermaid, "is_wsl", lambda: False)
    monkeypatch.setattr(app_module, "open_in_browser", pages.append)
    return pages


def test_v_opens_saved_file_and_ctrl_o_unsaved_text(tmp_path, opened):
    root = tmp_path / "n"
    root.mkdir()
    note = root / "a.md"
    note.write_text(f"# A\n\n{DIAGRAM}\n")

    async def steps(app, pilot):
        await press(pilot, "v")
        assert len(opened) == 1 and "flowchart TD" in opened[0].read_text()
        await press(pilot, "e")
        app.editor.insert("Neu ")
        await press(pilot, "ctrl+o")
        assert len(opened) == 2 and "Neu " in opened[1].read_text()
        assert app.dirty  # nichts gespeichert

    run_app(root.resolve(), note.resolve(), steps)


def test_ctrl_g_inserts_diagram(tmp_path):
    root = tmp_path / "n"
    root.mkdir()
    note = root / "a.md"
    note.write_text("Text\n")

    async def steps(app, pilot):
        await press(pilot, "e")
        await press(pilot, "ctrl+g")
        await press(pilot, "enter")  # erste Vorlage: flowchart
        lines = app.editor.text.split("\n")
        assert lines[:4] == ["Text", "", "```mermaid", "flowchart TD"]
        assert app.editor.cursor_location == (3, len("flowchart TD"))
        # Im Codeblock wird nichts eingefügt.
        before = app.editor.text
        await press(pilot, "ctrl+g")
        assert len(app.screen_stack) == 1 and app.editor.text == before

    run_app(root.resolve(), note.resolve(), steps)
