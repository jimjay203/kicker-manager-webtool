"""Datenbankzugriff -- zwei getrennte SQLite-Dateien, eine Verbindung.

Diese Trennung ist ein Abnahmekriterium des Projekts, keine Stilfrage:

- **kicker.db** ist das Ergebnis der externen Ingest-Pipeline (siehe
  PROJECT_CONTEXT.md Abschnitt 2, separates Repo). Dieses Webtool öffnet sie
  ausschließlich lesend -- nicht nur per Konvention, sondern über den
  SQLite-URI-Modus "mode=ro": ein versehentlicher Schreibzugriff auf eine
  `kicker.*`-Tabelle schlägt mit "attempt to write a readonly database" fehl,
  statt still zu funktionieren.
- **planner.db** enthält ausschließlich, was dieses Webtool selbst schreibt
  (Annotationen, Meldungen, Szenarien) und wird als "main"-Schema geöffnet.
  Sie ist jederzeit ohne Datenverlust an der Ingest-Seite wegwerfbar; die
  Ingest-Pipeline rührt sie nie an.

Warum planner.db die Hauptverbindung ist und kicker.db angehängt wird (nicht
umgekehrt): Kennzahlen-Views, die Tabellen aus beiden Dateien lesen, müssen
als TEMP VIEW angelegt werden, nie als persistente View in einer der beiden
Dateien. Eine im Referenzprojekt kicker-manager real aufgetretene Falle:
eine dauerhafte, datenbankübergreifende View in Datei A, die auf Datei B
zeigt, macht A für jeden künftigen eigenständigen Zugriff unbenutzbar
(SQLite prüft beim Öffnen alle gespeicherten Objekte, meldet dann
"malformed database schema"). TEMP VIEWs leben nur in der laufenden
Verbindung und werden hier bei jedem get_connection()-Aufruf neu angelegt --
beide Dateien bleiben für sich genommen jederzeit gültig und öffnbar.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

PLANNER_DB_PATH = os.getenv("PLANNER_DB_PATH", "data/planner.db")
KICKER_DB_PATH = os.getenv("KICKER_DB_PATH", "data/kicker.db")

SCHEMA_PLANNER_SQL = Path(__file__).parent / "schema_planner.sql"
VIEWS_SQL = Path(__file__).parent / "views.sql"


def get_connection() -> sqlite3.Connection:
    """Öffnet planner.db (mit Schema), hängt kicker.db lesend an, legt die
    TEMP-Kennzahlen-Views neu an. Wirft, wenn kicker.db fehlt -- dieses
    Webtool erzeugt sie nie selbst, sie muss aus der Ingest-Pipeline
    vorhanden sein (siehe README.md)."""
    planner_path = Path(PLANNER_DB_PATH)
    planner_path.parent.mkdir(parents=True, exist_ok=True)

    kicker_path = Path(KICKER_DB_PATH)
    if not kicker_path.exists():
        raise FileNotFoundError(
            f"kicker.db nicht gefunden unter {kicker_path} -- diese Datei kommt aus der "
            "separaten Ingest-Pipeline (PROJECT_CONTEXT.md Abschnitt 2) und wird von diesem "
            "Webtool nie selbst erzeugt. Pfad über KICKER_DB_PATH konfigurierbar."
        )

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
