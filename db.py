"""Datenbankzugriff -- vier getrennte SQLite-Dateien, eine Verbindung.

Diese Trennung ist ein Abnahmekriterium des Projekts, keine Stilfrage:

- **kicker.db** wird von kicker_ingest.py befüllt (portiert aus dem
  ehemals separaten kicker-manager-Repo, siehe PROJECT_CONTEXT.md Abschnitt
  2), über den Trigger-Endpoint /api/ingest-status/trigger und die
  Datenpflege-Seite anstoßbar -- mit Backup vor jedem Lauf und einer
  Plausibilitätsprüfung, die den erwarteten Vorsaison-Spiegel-Umbruch von
  einem kaputten Abruf unterscheidet (kicker_ingest_safety.py). Der
  laufende Webprozess selbst öffnet sie trotzdem ausschließlich lesend --
  nicht nur per Konvention, sondern über den SQLite-URI-Modus "mode=ro":
  ein versehentlicher Schreibzugriff auf eine `kicker.*`-Tabelle aus dem
  Anfrage-Pfad schlägt mit "attempt to write a readonly database" fehl,
  statt still zu funktionieren. kicker_ingest.py öffnet dieselbe Datei für
  seine eigenen Läufe separat und schreibbar (eigene sqlite3-Verbindung,
  nicht über get_connection()).
- **planner.db** enthält ausschließlich, was dieses Webtool selbst schreibt
  als echte Handeingabe (Annotationen, Szenarien) plus gecachte Modell-/
  Simulationsläufe, und wird als "main"-Schema geöffnet. Sie ist jederzeit
  ohne Datenverlust an der Ingest-Seite wegwerfbar; die Ingest-Pipeline
  rührt sie nie an.
- **understat.db** ist selbst-tragend für alles understat-Bezogene: die
  granularen Rohdaten pro Spiel/Spieler (Kader-Zeilen, Schüsse) aus
  `understat/json/` (`understat_ingest.py`) UND die Saison-Aggregate + die
  Verknüpfung zu kicker-IDs, gespiegelt aus `kicker.db` (`understat_mirror.py`
  -- kicker.db bleibt dabei der Ursprung, drei Feldgruppen dort sind aus den
  lokalen JSONs nicht rekonstruierbar, siehe `schema_understat.sql`). Der
  Webprozess hängt sie wie kicker.db nur lesend an (`mode=ro`).
- **ligainsider.db** enthält alles, was dieses Webtool selbst von
  LigaInsider abruft: die Verletzten-/Gesperrten-Pipeline (Sammeln/
  Extrahieren/Vorschlagen/Bestätigen, `raw_payload`/`meldung`/`xref_player`/
  `xref_team`) und die Ranking-Tabellen (`ligainsider_ranking_scraper.py`/
  `_ingest.py`), siehe `schema_ligainsider.sql`. Anders als kicker.db/
  understat.db wird sie vom Webprozess selbst beschrieben (der
  news-queue-Router bestätigt Meldungen zur Laufzeit über
  `ligainsider_confirm.accept()`) -- deshalb schreibbar angehängt, kein
  `mode=ro`.

Warum planner.db die Hauptverbindung ist und die anderen drei angehängt
werden (nicht umgekehrt): Kennzahlen-Views, die Tabellen aus mehreren
Dateien lesen, müssen als TEMP VIEW angelegt werden, nie als persistente
View in einer der Dateien. Eine im Referenzprojekt kicker-manager real
aufgetretene Falle: eine dauerhafte, datenbankübergreifende View in Datei A,
die auf Datei B zeigt, macht A für jeden künftigen eigenständigen Zugriff
unbenutzbar (SQLite prüft beim Öffnen alle gespeicherten Objekte, meldet
dann "malformed database schema"). TEMP VIEWs leben nur in der laufenden
Verbindung und werden hier bei jedem get_connection()-Aufruf neu angelegt --
alle vier Dateien bleiben für sich genommen jederzeit gültig und öffnbar.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

PLANNER_DB_PATH = os.getenv("PLANNER_DB_PATH", "data/planner.db")
KICKER_DB_PATH = os.getenv("KICKER_DB_PATH", "data/kicker.db")
UNDERSTAT_DB_PATH = os.getenv("UNDERSTAT_DB_PATH", "data/understat.db")
LIGAINSIDER_DB_PATH = os.getenv("LIGAINSIDER_DB_PATH", "data/ligainsider.db")

SCHEMA_PLANNER_SQL = Path(__file__).parent / "schema_planner.sql"
SCHEMA_UNDERSTAT_SQL = Path(__file__).parent / "schema_understat.sql"
SCHEMA_LIGAINSIDER_SQL = Path(__file__).parent / "schema_ligainsider.sql"
VIEWS_SQL = Path(__file__).parent / "views.sql"


def _ensure_schema_exists(path: Path, schema_sql: Path) -> None:
    """Legt eine leere, angehängte Datei mit ihrem Schema an, falls sie noch
    nicht existiert -- für understat.db/ligainsider.db, deren Ingest/Scraper
    noch nicht gelaufen sein muss, damit der Webprozess trotzdem startet."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(schema_sql.read_text())
    conn.close()


def get_connection() -> sqlite3.Connection:
    """Öffnet planner.db (mit Schema), hängt kicker.db read-only,
    understat.db read-only und ligainsider.db schreibbar an, legt die
    TEMP-Kennzahlen-Views neu an. Wirft, wenn kicker.db fehlt -- diese
    Funktion (der Anfrage-Pfad des Webprozesses) erzeugt sie nie selbst,
    sie muss einmal über kicker_ingest.py (CLI oder Trigger-Endpoint,
    siehe README.md) angelegt worden sein. understat.db/ligainsider.db sind
    dagegen kein hartes Voraussetzungskriterium: existieren sie noch nicht
    (Ingest/Scraper noch nicht gelaufen), werden sie hier einmalig leer mit
    ihrem Schema angelegt, damit die zugehörigen TEMP-Views in views.sql
    anlegbar bleiben und der Webprozess auch ohne bereits gelaufenen
    Ingest/Scraper startet."""
    planner_path = Path(PLANNER_DB_PATH)
    planner_path.parent.mkdir(parents=True, exist_ok=True)

    kicker_path = Path(KICKER_DB_PATH)
    if not kicker_path.exists():
        raise FileNotFoundError(
            f"kicker.db nicht gefunden unter {kicker_path} -- einmal `python3 kicker_ingest.py` "
            "laufen lassen (CLI) oder über die Datenpflege-Seite/den Trigger-Endpoint anstoßen "
            "(PROJECT_CONTEXT.md Abschnitt 2). Pfad über KICKER_DB_PATH konfigurierbar."
        )

    understat_path = Path(UNDERSTAT_DB_PATH)
    _ensure_schema_exists(understat_path, SCHEMA_UNDERSTAT_SQL)

    ligainsider_path = Path(LIGAINSIDER_DB_PATH)
    _ensure_schema_exists(ligainsider_path, SCHEMA_LIGAINSIDER_SQL)

    # uri=True auf der Hauptverbindung ist notwendig, damit SQLite den
    # "file:...?mode=ro"-URI im nachfolgenden ATTACH überhaupt als URI statt
    # als wörtlichen Dateinamen interpretiert (Python-Verhalten, getestet) --
    # der Pfad von planner.db selbst bleibt ein normaler Dateipfad.
    conn = sqlite3.connect(f"file:{planner_path.resolve()}", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PLANNER_SQL.read_text())

    kicker_uri = f"file:{kicker_path.resolve()}?mode=ro"
    conn.execute("ATTACH DATABASE ? AS kicker", (kicker_uri,))

    understat_uri = f"file:{understat_path.resolve()}?mode=ro"
    conn.execute("ATTACH DATABASE ? AS understat", (understat_uri,))

    # ligainsider.db ist schreibbar angehängt -- kein mode=ro, siehe
    # Moduldocstring. Ein einfacher Dateipfad genügt hier (kein file:-URI
    # nötig), ATTACH unterstützt beides.
    conn.execute("ATTACH DATABASE ? AS ligainsider", (str(ligainsider_path.resolve()),))

    conn.executescript(VIEWS_SQL.read_text())

    return conn


def init_db() -> None:
    """Legt planner.db mit Schema an, falls sie noch nicht existiert --
    idempotent, für den Aufruf beim App-Start (main.py) gedacht."""
    conn = get_connection()
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Generische Upsert-Helfer -- jeder Schreibpfad läuft darüber, nie ein
# nacktes INSERT ohne Konfliktbehandlung.
# --------------------------------------------------------------------------

def upsert_by_key(conn: sqlite3.Connection, table: str, key_column: str, data: dict) -> None:
    """Upsert für Tabellen mit einer einzelnen Primary-Key-Spalte."""
    columns = list(data.keys())
    placeholders = ", ".join(f":{c}" for c in columns)
    updates = ", ".join(f"{c}=excluded.{c}" for c in columns if c != key_column)
    conn.execute(
        f"""
        INSERT INTO {table} ({", ".join(columns)}) VALUES ({placeholders})
        ON CONFLICT({key_column}) DO UPDATE SET {updates}
        """,
        data,
    )


def replace_rows(conn: sqlite3.Connection, table: str, where_column: str, where_value, columns: list[str], rows: list[tuple]) -> None:
    """Ersetzt alle Zeilen zu einem Schlüssel (Delete+Insert) -- für
    Tabellen ohne eigenen Primary Key je Zeile (z. B. Zeitreihen)."""
    conn.execute(f"DELETE FROM {table} WHERE {where_column} = ?", (where_value,))
    if rows:
        placeholders = ", ".join("?" for _ in columns)
        conn.executemany(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})", rows)
