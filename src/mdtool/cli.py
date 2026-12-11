"""Einstiegspunkt für die Kommandozeile."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import __version__
from .store import Store, is_hidden, is_markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mdtool", description="Markdown-Dateien und Ordner im Terminal verwalten."
    )
    parser.add_argument(
        "pfad",
        nargs="?",
        default=".",
        help="Ordner oder Markdown-Datei (Standard: aktueller Ordner)",
    )
    parser.add_argument(
        "--vorlagen",
        action="store_true",
        help="Standardvorlagen nach ~/.config/mdtool/templates kopieren "
        "(Vorhandenes bleibt unverändert, außer mit --force)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="mit --vorlagen: vorhandene Vorlagen ersetzen, alte als .bak sichern",
    )
    parser.add_argument("--version", action="version", version=f"mdtool {__version__}")
    args = parser.parse_args(argv)

    if args.force and not args.vorlagen:
        parser.error("--force gibt es nur zusammen mit --vorlagen")

    if args.vorlagen:
        from .templating import copy_defaults

        try:
            folder, copied, saved = copy_defaults(force=args.force)
        except OSError as error:
            parser.exit(1, f"mdtool: Kopieren fehlgeschlagen: {error}\n")
        print(f"Vorlagenordner: {folder}")
        if copied:
            print("Kopiert: " + ", ".join(copied))
        elif args.force:
            print("Kopiert: nichts, alle Vorlagen sind schon aktuell")
        else:
            print("Kopiert: nichts, alles schon da (ersetzen mit --force)")
        if saved:
            print("Alte Fassung gesichert: " + ", ".join(saved))
        return 0

    path = Path(args.pfad).expanduser()
    if not path.exists():
        parser.error(f"Pfad nicht gefunden: {path}")
    start: Path | None = None
    if not path.is_dir():
        if not (is_markdown(path) or is_hidden(path.name)):
            parser.error(f"Keine Markdown-Datei: {path}")
        start = path.resolve()
        path = start.parent

    from .app import MdToolApp  # erst hier, damit --help schnell bleibt

    MdToolApp(Store(path), start=start).run()
    return 0
