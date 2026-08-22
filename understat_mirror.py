#!/usr/bin/env python3
"""understat-Spiegel -- kopiert die Saison-Aggregate + kicker-Verknüpfung
aus kicker.db nach data/understat.db (schema_understat.sql), damit
understat.db selbst-tragend ist: alle understat-Fakten UND ihre
Verknüpfung zu pl-k.../tm-k... an einem Ort, die Views (views.sql) müssen
für understat-Auswertungen kein zweites Mal kicker.db anfassen.

Bewusst ein Spiegeln, kein Verschieben: kicker.db bleibt der Ursprung.
Drei Feldgruppen existieren ausschließlich dort und sind aus den lokalen
understat/json/-Spiel-Files nicht rekonstruierbar (stammen aus der
Saison-"teams"-Payload der externen Ingest-Pipeline, die hier nicht
vorliegt) -- understat_team_match.ppda_*/deep*/xpts,
understat_player_season.position/team_title, understat_match.forecast_w/d/l.
Jeder Lauf ist ein voller Refresh (Delete+Insert je Tabelle, eine
Transaktion) -- bei rund 11.000 Zeilen insgesamt kein Grund für ein
inkrementelles Verfahren.

Getrennt von understat_ingest.py (das bleibt für die Spiel-/Schuss-JSONs
zuständig, andere Quelle, andere Verantwortung).
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from pathlib import Path

log = logging.getLogger("understat.mirror")

SCHEMA_SQL = Path(__file__).parent / "schema_understat.sql"

# Reihenfolge informativ (SQLite erzwingt keine Cross-DB-FKs), aber sinnvoll:
# Teams/Spieler vor Match/Season, die referenzieren; xref zuletzt.
TABLES = [
    "understat_team",
    "understat_player",
    "understat_match",
    "understat_player_season",
    "understat_team_match",
    "xref_player",
    "xref_team",
]


def mirror(db_path: Path, kicker_db_path: Path) -> dict[str, int]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # uri=True auf der Hauptverbindung ist notwendig, damit SQLite den
    # "file:...?mode=ro"-URI im ATTACH als URI statt als wörtlichen
    # Dateinamen interpretiert (siehe db.py, dasselbe Muster).
    conn = sqlite3.connect(f"file:{db_path.resolve()}", uri=True)
    conn.executescript(SCHEMA_SQL.read_text())
    conn.execute("ATTACH DATABASE ? AS kicker", (f"file:{kicker_db_path.resolve()}?mode=ro",))

    counts: dict[str, int] = {}
    conn.execute("BEGIN")
    try:
        for table in TABLES:
            conn.execute(f"DELETE FROM {table}")
            conn.execute(f"INSERT INTO {table} SELECT * FROM kicker.{table}")
            counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.close()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=Path("data/understat.db"))
    parser.add_argument("--kicker-db", type=Path, default=Path("data/kicker.db"))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if not args.kicker_db.exists():
        log.error("%s existiert nicht", args.kicker_db)
        return 1

    counts = mirror(args.db, args.kicker_db)
    for table, n in counts.items():
        log.info("  %-24s %6d Zeilen", table, n)
    log.info("Fertig: %d Tabellen gespiegelt aus %s nach %s", len(counts), args.kicker_db, args.db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
