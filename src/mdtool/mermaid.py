"""Mermaid-Diagramme: Hinweis in der Vorschau, Vorlagen, Ansicht im Browser.

Die Browser-Ansicht ist eine HTML-Seite im Cache-Ordner. mermaid.js wird
mitgeliefert, es braucht also kein Internet.
"""

from __future__ import annotations

import hashlib
import html
import os
import platform
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from markdown_it import MarkdownIt

from .typing_aids import FENCE, frontmatter_as_code

MERMAID_VERSION = "12.4.1"
HINT = "▸ *Mermaid-Diagramm, mit* `v` *im Browser ansehen*"

# Vorlagen für Strg+G im Editor: (Name, Beschreibung, Inhalt ohne Codezaun)
SNIPPETS: list[tuple[str, str, str]] = [
    (
        "flowchart",
        "Ablauf mit Entscheidungen",
        "flowchart TD\n"
        "    A[Start] --> B{Entscheidung?}\n"
        "    B -->|ja| C[Schritt]\n"
        "    B -->|nein| D[Anderer Schritt]\n"
        "    C --> E[Ende]\n"
        "    D --> E",
    ),
    (
        "sequenceDiagram",
        "Nachrichten zwischen Beteiligten",
        "sequenceDiagram\n"
        "    participant A as Anna\n"
        "    participant B as Server\n"
        "    A->>B: Anfrage\n"
        "    B-->>A: Antwort",
    ),
    (
        "gantt",
        "Zeitplan",
        "gantt\n"
        "    title Zeitplan\n"
        "    dateFormat YYYY-MM-DD\n"
        "    section Phase 1\n"
        "    Aufgabe A :a1, {date}, 7d\n"
        "    Aufgabe B :after a1, 5d",
    ),
    (
        "stateDiagram-v2",
        "Zustände und Übergänge",
        "stateDiagram-v2\n"
        "    [*] --> Offen\n"
        "    Offen --> InArbeit\n"
        "    InArbeit --> Erledigt\n"
        "    Erledigt --> [*]",
    ),
    (
        "classDiagram",
        "Klassen und Beziehungen",
        "classDiagram\n"
        "    class Notiz {\n"
        "        +String titel\n"
        "        +speichern()\n"
        "    }\n"
        "    Ordner \"1\" --> \"*\" Notiz",
    ),
    (
        "erDiagram",
        "Datenmodell",
        "erDiagram\n"
        "    KUNDE ||--o{ AUFTRAG : erteilt\n"
        "    AUFTRAG ||--|{ POSITION : enthaelt",
    ),
    (
        "mindmap",
        "Gedanken sammeln",
        "mindmap\n"
        "  root((Thema))\n"
        "    Idee A\n"
        "      Detail\n"
        "    Idee B",
    ),
    (
        "pie",
        "Kreisdiagramm",
        "pie title Verteilung\n"
        "    \"A\" : 40\n"
        "    \"B\" : 35\n"
        "    \"C\" : 25",
    ),
]


class ViewError(Exception):
    """Fehler mit einer Meldung, die direkt angezeigt werden kann."""


# -- Text ----------------------------------------------------------------------


def _fence_info(rest: str) -> str:
    return rest.strip().split(maxsplit=1)[0].lower() if rest.strip() else ""


def mark_diagrams(text: str) -> tuple[str, int]:
    """Setzt vor jeden Mermaid-Block einen Hinweis; liefert auch deren Anzahl."""
    out: list[str] = []
    fence = ""
    count = 0
    for line in text.split("\n"):
        match = FENCE.match(line)
        if match:
            marks, rest = match.groups()
            if not fence:
                if marks[0] == "~" or "`" not in rest:
                    fence = marks
                    if _fence_info(rest) == "mermaid":
                        out += [HINT, ""]
                        count += 1
            elif marks[0] == fence[0] and len(marks) >= len(fence) and not rest.strip():
                fence = ""
        out.append(line)
    return "\n".join(out), count


def snippet_block(content: str, today: str) -> str:
    """Ein vollständiger Mermaid-Block mit Codezaun, endet mit Zeilenumbruch."""
    return f"```mermaid\n{content.replace('{date}', today)}\n```\n"


# -- HTML ----------------------------------------------------------------------

PAGE = """\
<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<base href="{base}">
<style>
:root {{ color-scheme: light dark; --fg: #1f2328; --bg: #ffffff; --muted: #59636e;
  --line: #d1d9e0; --code: #f6f8fa; --link: #0969da; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --fg: #e6edf3; --bg: #0d1117; --muted: #9198a1; --line: #3d444d;
    --code: #151b23; --link: #4493f8; }}
}}
body {{ margin: 0; background: var(--bg); color: var(--fg);
  font: 16px/1.6 -apple-system, "Segoe UI", system-ui, sans-serif; }}
main {{ max-width: 52rem; margin: 0 auto; padding: 2rem 1rem 4rem; }}
header {{ color: var(--muted); font-size: .85rem; border-bottom: 1px solid var(--line);
  padding-bottom: .5rem; margin-bottom: 1.5rem; word-break: break-all; }}
a {{ color: var(--link); }}
pre, code {{ font-family: ui-monospace, Menlo, Consolas, monospace; font-size: .9em; }}
pre {{ background: var(--code); padding: .8rem 1rem; border-radius: 6px; overflow-x: auto; }}
:not(pre) > code {{ background: var(--code); padding: .1em .35em; border-radius: 4px; }}
pre.mermaid {{ background: transparent; text-align: center; }}
table {{ border-collapse: collapse; }}
th, td {{ border: 1px solid var(--line); padding: .3rem .7rem; }}
blockquote {{ margin: 0; padding-left: 1rem; border-left: 3px solid var(--line);
  color: var(--muted); }}
img {{ max-width: 100%; }}
</style>
</head>
<body>
<main>
<header>{source}</header>
{body}
</main>
<script src="{script}"></script>
<script>
mermaid.initialize({{
  startOnLoad: true,
  theme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "default",
}});
</script>
</body>
</html>
"""


def _parser() -> MarkdownIt:
    parser = MarkdownIt("gfm-like")
    default_fence = parser.renderer.rules["fence"]

    def fence(renderer, tokens, index, options, env):
        token = tokens[index]
        if _fence_info(token.info) == "mermaid":
            return f'<pre class="mermaid">{html.escape(token.content)}</pre>\n'
        return default_fence(tokens, index, options, env)

    parser.add_render_rule("fence", fence)
    return parser


def to_html(text: str, source: str, base: str, script: str) -> str:
    """Ganze Seite; base und script sind file://-Adressen."""
    body = _parser().render(frontmatter_as_code(text))
    return PAGE.format(
        title=html.escape(Path(source).name),
        source=html.escape(source),
        base=html.escape(base, quote=True),
        script=html.escape(script, quote=True),
        body=body,
    )


# -- Dateien und Browser -------------------------------------------------------


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "mdtool" / "browser"


def is_wsl() -> bool:
    return bool(os.environ.get("WSL_DISTRO_NAME")) or (
        sys.platform.startswith("linux")
        and "microsoft" in platform.uname().release.lower()
    )


def _windows_path(path: Path) -> str:
    try:
        result = subprocess.run(
            ["wslpath", "-w", str(path)], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ViewError(f"wslpath nicht nutzbar: {error}") from error
    if result.returncode != 0 or not result.stdout.strip():
        raise ViewError(f"wslpath fehlgeschlagen: {result.stderr.strip()}")
    return result.stdout.strip()


def file_url(path: Path, wsl: bool = False) -> str:
    """Adresse, unter der der Browser die Datei findet (unter WSL der Windows-Browser)."""
    if wsl:
        return windows_url(_windows_path(path))
    return path.as_uri()


def windows_url(windows_path: str) -> str:
    r"""`\\server\share\x` oder `C:\x` als file://-Adresse."""
    path = windows_path.replace("\\", "/")
    if path.startswith("//"):
        return "file:" + quote(path)
    return "file:///" + quote(path, safe="/:")


def _script(folder: Path) -> Path:
    """mermaid.js im Cache; wird nur beim ersten Mal oder nach Updates kopiert."""
    target = folder / f"mermaid-{MERMAID_VERSION}.min.js"
    if not target.exists():
        data = files("mdtool").joinpath("assets", "mermaid.min.js").read_bytes()
        temp = target.with_name(target.name + ".tmp")
        temp.write_bytes(data)
        os.replace(temp, target)
    return target


def write_page(text: str, path: Path, shown_as: str) -> Path:
    """Schreibt die HTML-Seite für eine Markdown-Datei und liefert ihren Pfad."""
    wsl = is_wsl()
    folder = cache_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        script = _script(folder)
        key = hashlib.sha256(str(path).encode()).hexdigest()[:10]
        page = folder / f"{path.stem}-{key}.html"
        base = file_url(path.parent, wsl).rstrip("/") + "/"
        content = to_html(text, shown_as, base, file_url(script, wsl))
        page.write_text(content, "utf-8")
    except OSError as error:
        raise ViewError(f"Browser-Ansicht nicht erstellt: {error}") from error
    return page


def open_command(page: Path, system: str, wsl: bool, which=shutil.which) -> list[str] | None:
    """Befehl, der die Seite im Standardbrowser öffnet; None: keiner gefunden."""
    if system == "darwin":
        return ["open", str(page)]
    if wsl:
        if which("wslview"):
            return ["wslview", str(page)]
        if which("explorer.exe"):
            return ["explorer.exe", _windows_path(page)]
    if which("xdg-open"):
        return ["xdg-open", str(page)]
    return None


def open_in_browser(page: Path) -> None:
    command = open_command(page, sys.platform, is_wsl())
    if command is None:
        raise ViewError(
            f"Kein Programm zum Öffnen gefunden. Die Seite liegt unter {page}"
        )
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise ViewError(f"{command[0]} konnte nicht gestartet werden: {error}") from error
