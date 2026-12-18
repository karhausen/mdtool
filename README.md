# mdtool

Markdown-Dateien und Ordner im Terminal lesen, anlegen, ändern, verschieben
und löschen. Für Debian und WSL, benötigt Python 3.10 oder neuer.

## Installation

```bash
sudo apt install pipx
pipx ensurepath          # danach ein neues Terminal öffnen
pipx install ./mdtool    # im Ordner oberhalb des Projekts ausführen
```

Aktualisieren nach Änderungen am Code: `pipx install --force ./mdtool`.

## Start

```bash
mdtool                   # aktueller Ordner
mdtool ~/notizen         # bestimmter Ordner
mdtool ~/notizen/todo.md # Datei direkt anzeigen
```

## Tasten

| Taste | Funktion |
|---|---|
| `↑` `↓` | Auswahl bewegen, rechts erscheint die Vorschau |
| `Enter` | Ordner auf-/zuklappen, bei Dateien in die Vorschau wechseln |
| `Tab` | zwischen Baum und Vorschau wechseln |
| `/` | suchen in Dateinamen und Text oder nach Feldern filtern; `Enter` öffnet den Treffer |
| `n` / `o` | neue Datei / neuer Ordner im ausgewählten Ordner |
| `e` | bearbeiten (`Strg+S` speichert, `Esc` beendet) |
| `E` | im externen Editor öffnen (`$VISUAL`, `$EDITOR`, sonst `nano`) |
| `f` | Frontmatter aus der Vorlage einfügen, falls die Markdown-Datei keines hat |
| `s` / `p` | Status / Priorität im Frontmatter setzen |
| `r` / `m` / `d` | umbenennen / verschieben / löschen |
| `g` | Git: Änderungen committen, holen und hochladen |
| `v` | Datei mit Mermaid-Diagrammen im Browser ansehen |
| `.` | versteckte Dateien ein-/ausblenden |
| `F5` | neu einlesen |
| `h`, `?`, `F1` | Hilfe mit allen Tasten (`F1` auch im Editor) |
| `q`, `Strg+Q` | beenden |

## Schreibhilfen im Editor

- `Enter` führt Aufzählungen, nummerierte Listen und Checkboxen fort. In einem
  leeren Punkt beendet `Enter` die Liste. In Codeblöcken passiert nichts davon.
- `[` wird zu `[ ]`, der Cursor steht direkt hinter der Klammer. Das nächste
  Zeichen ersetzt das Leerzeichen, `Leertaste` und `]` springen weiter.
- `Strg+T` hakt die Checkbox der Zeile ab oder wieder auf. Aus einem
  Listenpunkt ohne Checkbox oder einer normalen Zeile wird eine Checkbox. Mit
  einer Markierung gilt das für alle markierten Zeilen.
- `Strg+G` fügt ein Mermaid-Diagramm aus einer Vorlage ein, `Strg+O` zeigt
  den aktuellen Stand im Browser, auch ungespeichert (siehe Diagramme).
- `Strg+L` und `Tab` helfen bei Tabellen (siehe Tabellen).
- Beim Speichern einer geänderten Datei wird `updated:` im Frontmatter auf das
  heutige Datum gesetzt, falls das Feld vorhanden ist. Das gilt nicht für den
  externen Editor.

## Vorlagen

Neue Markdown-Dateien beginnen mit Frontmatter, neue Ordner erhalten eine
`.policy.yaml`. Eigene Vorlagen gehören nach `~/.config/mdtool/templates/`:

```bash
mdtool --vorlagen        # kopiert die Standardvorlagen dorthin
```

Vorhandene Dateien werden dabei nicht überschrieben. Mit
`mdtool --vorlagen --force` werden sie durch die aktuellen Standardvorlagen
ersetzt, etwa nach einem Update. Die alte Fassung wird vorher als
`datei.md.bak` bzw. `ordner.yaml.bak` gesichert (eine ältere Sicherung wird
dabei ersetzt), unveränderte Vorlagen bleiben unberührt. Danach `datei.md` und
`ordner.yaml` dort anpassen. In `datei.md` werden `{{title}}` und `{{date}}`
ersetzt. Fehlt eine Datei dort, gilt die mitgelieferte Vorlage aus
`src/mdtool/templates/`.

Bei bestehenden Markdown-Dateien ohne Frontmatter fügt `f` es ein. Der Titel
ist dann die erste `#`-Überschrift, sonst der Dateiname. Die Datei öffnet sich
dabei im Editor und wird erst mit `Strg+S` gespeichert.

## Metadaten

`s` setzt den Status (`active`, `waiting`, `done`, `archived`), `p` die
Priorität (`low`, `normal`, `high`) der ausgewählten Datei. Der aktuelle Wert
ist vorausgewählt. Die Datei wird sofort gespeichert, `updated:` wird dabei auf
heute gesetzt. Fehlt das Feld, wird es am Ende des Frontmatters ergänzt.

In der Suche (`/`) filtern Anfragen aus `feld:wert` das Frontmatter statt den
Text zu durchsuchen:

```text
status:active                 Status enthält „active“
tag:projekt priority:high     beide Bedingungen
owner:                        Feld vorhanden, aber leer
```

Groß-/Kleinschreibung spielt keine Rolle, der Wert muss nur enthalten sein.
`tag:` steht für `tags:`. Listen in der Form `[a, b]` und mit `- eintrag`
werden verstanden. Sobald ein Wort kein `feld:wert` ist, wird normal gesucht.

## Tabellen

Im Editor gilt in einer Markdown-Tabelle:

- `Tab` springt zur nächsten Zelle und markiert ihren Inhalt, `Shift+Tab` zur
  vorigen. Dabei wird die Tabelle ausgerichtet: Spalten gleich breit, auch mit
  Umlauten und Emojis. `Tab` in der letzten Zelle legt eine neue Zeile an.
  Außerhalb von Tabellen rückt `Tab` wie bisher ein.
- `Strg+L` öffnet das Tabellen-Menü (tippen filtert): Tabelle ausrichten,
  Zeile darüber/darunter einfügen oder löschen, Spalte links/rechts einfügen,
  löschen oder verschieben, Spalte links, zentriert oder rechts ausrichten
  bzw. die Ausrichtung entfernen. Jede Aktion lässt sich mit `Strg+Z`
  zurücknehmen.
- Steht der Cursor in keiner Tabelle, fragt `Strg+L` nach der Größe, z. B.
  `3x4` für 3 Spalten und 4 Zeilen, und fügt eine leere Tabelle ein. Die
  nötigen Leerzeilen davor und danach werden ergänzt.
- Beim Speichern wird die Tabelle ausgerichtet, in der der Cursor steht.
  Andere Tabellen der Datei bleiben, wie sie sind.

Als Tabelle gilt, was eine Trennzeile wie `|---|---|` unter der Kopfzeile hat.
Ein `|` im Zelltext wird als `\|` geschrieben.

## Diagramme (Mermaid)

Diagramme stehen als Codeblock mit `mermaid` in der Datei:

````markdown
```mermaid
flowchart TD
    A[Start] --> B[Ende]
```
````

Das Terminal kann sie nicht zeichnen. Die Vorschau zeigt deshalb über jedem
Diagramm einen Hinweis und darunter den Code. `v` öffnet die ausgewählte Datei
mit allen Diagrammen im Standardbrowser, im Editor tut das `Strg+O` mit dem
aktuellen, auch ungespeicherten Stand. Die Seite wird unter
`~/.cache/mdtool/browser/` abgelegt, im Notizordner entsteht nichts. Nach
Änderungen einfach noch einmal `v` drücken und die Seite im Browser neu laden.

mermaid.js (Version 12.4.1, MIT-Lizenz) wird mitgeliefert, die Ansicht
funktioniert also ohne Internet. Geöffnet wird mit `open` (macOS), unter WSL
mit `wslview` (Paket `wslu`) oder sonst über `explorer.exe`, unter Linux mit
`xdg-open`.

Im Editor fügt `Strg+G` ein Beispiel ein: Flowchart, Sequenz, Gantt, Zustände,
Klassen, Datenmodell, Mindmap oder Kreisdiagramm. Steht der Cursor in einer
leeren Zeile, ersetzt der Block sie, sonst kommt er darunter.

## Git

Liegt der Basisordner in einem Git-Repository, zeigt die Kopfzeile rechts den
Branch und den Stand, z. B. `⎇ main ●3 ↑1` (3 Änderungen, 1 Commit noch nicht
hochgeladen, `↓` für Commits auf dem Server). `g` öffnet den Abgleich:

- **Abgleichen** (`Enter`) committet alle Änderungen im Basisordner mit der
  angezeigten Nachricht, holt neue Commits (`git pull --rebase`) und lädt
  hoch. Gelöschte Dateien werden mit committet.
- **Nur holen** holt neue Commits, ohne etwas zu committen.

Committet wird nur, was im Basisordner liegt, auch wenn das Repository größer
ist. Git fragt dabei nie nach einem Passwort: Die Zugangsdaten müssen
gespeichert sein (SSH-Agent oder Credential-Helper). Sonst erscheint eine
Meldung, und ein einmaliges `git pull` im Terminal richtet das ein.

Bei einem Konflikt wird das Holen sofort zurückgenommen. Dein Commit bleibt
erhalten, den Konflikt löst du im Terminal. Ebenso bei laufendem Merge oder
Rebase, ohne ausgecheckten Branch oder ohne Upstream.

## Gut zu wissen

- Das Tool arbeitet nur im Basisordner. Symlinks nach außen werden ausgeblendet.
- Angezeigt werden Ordner, Dateien mit `.md` oder `.markdown` sowie versteckte
  Dateien und Ordner (außer `.git`). Beim Anlegen wird `.md` ergänzt, außer der
  Name beginnt mit einem Punkt.
- Die Suche berücksichtigt nur angezeigte Dateien bis 2 MB und höchstens
  20 Treffer pro Datei.
- Bestehendes wird beim Anlegen, Umbenennen und Verschieben nie überschrieben.
  Wurde eine Datei inzwischen außerhalb geändert, fragt das Speichern nach.
- Löschen verschiebt in den Papierkorb. Ist er nicht nutzbar (unter WSL auf
  `/mnt/c` möglich), wird vor dem endgültigen Löschen noch einmal gefragt.
- Beim Löschen eines Ordners wird auch sein nicht sichtbarer Inhalt gezählt.
- Zeilenenden (LF/CRLF), BOM und Dateirechte bleiben erhalten. Gemischte
  Zeilenenden werden beim Speichern vereinheitlicht. Gelesen wird nur UTF-8.

## Entwicklung

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
