#!/usr/bin/env python3
"""Rekonstruiert fehlende player_season-Zeilen aus player_match + match.

Die kicker-Saisondatei ist keine historische Kaderliste, sondern eine
Registrierungs-Momentaufnahme: sie listet einen Spieler nur unter dem
Verein/der Liga, in der er *aktuell* geführt wird. Wechselt ein ganzer
Verein die Liga (Auf-/Abstieg), verschwindet sein kompletter Kader aus der
Datei der alten Saison -- obwohl die Spieltagsdaten (player_match) seine
Einsätze und Punkte vollständig enthalten. Betrifft 72-392 Spieler je
Saison, siehe PROJECT_CONTEXT.md Abschnitt 2.

Dieses Modul füllt genau diese Lücke: für jede (player_id, season_id)-
Kombination mit player_match-Zeilen, aber ohne player_season-Zeile, wird
eine abgeleitete Zeile eingefügt (herkunft='abgeleitet'). Bestehende
Payload-Zeilen (herkunft='payload') werden nie angefasst -- taucht ein
Spieler später doch in einer Saisondatei auf, gewinnt die Payload-Zeile
automatisch, weil hier nur Lücken gefüllt werden.

Nicht ableitbar sind Position, Marktwert, Rückennummer, Größe, Gewicht --
die bleiben NULL. Punkte-, Einsatz- und Kartenzahlen werden aus
player_match aggregiert und sind exakt reproduzierbar. Wichtig dabei:
Einsatzzähler (starter, mvp, clean_sheet, joker) laufen über die jeweilige
pts_*-Spalte (> 0), nicht über die status-Spalte -- vereinzelt trägt eine
Zeile status='STARTER', aber pts_starter=0 (Datenanomalie in player_match,
kein Bonusverlust), status allein hätte das falsch mitgezählt.

Wird bei jedem kicker_ingest.py-Lauf nachgezogen, sobald der Vorsaison-
Umbruch erkannt wurde (siehe kicker_ingest_safety.py), damit Aufsteiger
keine Kaderlücke behalten.
"""
from __future__ import annotations

import argparse
import collections
import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from kicker_ingest import DEFAULT_DB_PATH, SCHEMA_PATH

log = logging.getLogger("derive_player_season")

# Punkte je Gelb-Rot-/Rot-Karte sind laut Regelwerk über alle Saisons
# konstant (PROJECT_CONTEXT.md 3.3, per Regel-Audit verifiziert) -- anders
# als Startelf-/Assist-Bonus, deshalb hier fest verdrahtet statt
# saisonabhängig zurückgerechnet.
PTS_CARD_YELLOW_RED = -3
PTS_CARD_RED = -6

# Ab welchem Anteil des häufigsten Vereins der zweithäufigste als echter
# Vereinswechsel innerhalb der Saison gilt (Wintertransfer), statt als
# Rauschen (z. B. zwei Spiele gegen denselben Gegner).
AMBIGUOUS_THRESHOLD_RATIO = 0.3
AMBIGUOUS_THRESHOLD_MIN = 5


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_db(path: Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text())
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(player_season)")}
    if "herkunft" not in columns:
        conn.execute(
            "ALTER TABLE player_season ADD COLUMN herkunft TEXT NOT NULL DEFAULT 'payload'"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_player_season_herkunft ON player_season (herkunft)"
    )


def season_ids(conn: sqlite3.Connection, liga: int | None, saison: int | None) -> list[str]:
    query = "SELECT season_id FROM season WHERE 1=1"
    params: list[int] = []
    if liga is not None:
        query += " AND liga = ?"
        params.append(liga)
    if saison is not None:
        query += " AND jahr = ?"
        params.append(saison)
    query += " ORDER BY liga, jahr"
    return [row[0] for row in conn.execute(query, params)]


def candidates(conn: sqlite3.Connection, season_id: str) -> list[str]:
    """Spieler mit player_match-Zeilen in dieser Saison, aber ohne
    Payload-Zeile. Bewusst nicht 'ohne player_season-Zeile jeglicher
    Herkunft' -- ein zuvor abgeleiteter Spieler bleibt Kandidat, damit ein
    erneuter Lauf ihn mit den aktuellen player_match-Daten neu berechnet,
    statt die alte Ableitung stehen zu lassen (derive_season löscht vorher
    alle 'abgeleitet'-Zeilen der Saison)."""
    rows = conn.execute(
        """
        SELECT DISTINCT pm.player_id
        FROM player_match pm
        JOIN match m ON m.match_id = pm.match_id
        WHERE m.season_id = ?
          AND pm.player_id NOT IN (
              SELECT player_id FROM player_season
              WHERE season_id = ? AND herkunft = 'payload'
          )
        """,
        (season_id, season_id),
    ).fetchall()
    return [row[0] for row in rows]


def determine_team(
    conn: sqlite3.Connection, player_id: str, season_id: str
) -> tuple[str | None, bool]:
    """Bestimmt den Verein über die Häufigkeit in (home_team_id, guest_team_id)
    je Spiel des Spielers: der eigene Verein steckt in jedem Spielpaar, der
    Gegner wechselt von Spiel zu Spiel -- der Verein mit der Zähl-Häufigkeit
    ~= Anzahl Spiele ist der eigene.

    Gibt (team_id, mehrdeutig) zurück. team_id ist None bei genau einem
    Spiel (aus einem einzigen Spielpaar nicht unterscheidbar, welche Seite
    der Spieler war). mehrdeutig=True bei einem echten Vereinswechsel
    innerhalb der Saison (Wintertransfer) -- der häufigere der beiden
    Vereine wird trotzdem als team_id übernommen, der Fall wird gezählt."""
    rows = conn.execute(
        """
        SELECT m.home_team_id, m.guest_team_id
        FROM player_match pm
        JOIN match m ON m.match_id = pm.match_id
        WHERE pm.player_id = ? AND m.season_id = ?
        """,
        (player_id, season_id),
    ).fetchall()
    if len(rows) <= 1:
        return None, False

    counter: collections.Counter[str] = collections.Counter()
    for home, guest in rows:
        if home:
            counter[home] += 1
        if guest:
            counter[guest] += 1

    ranked = counter.most_common()
    top_team, top_count = ranked[0]
    ambiguous = len(ranked) > 1 and ranked[1][1] >= max(
        top_count * AMBIGUOUS_THRESHOLD_RATIO, AMBIGUOUS_THRESHOLD_MIN
    )
    return top_team, ambiguous


_AGGREGATE_SQL = """
    SELECT
        COALESCE(SUM(pm.points), 0)             AS rating_sum,
        COALESCE(SUM(pm.pts_grade), 0)           AS rating_grade,
        COALESCE(SUM(pm.pts_goals), 0)           AS rating_goals,
        COALESCE(SUM(pm.pts_cards), 0)           AS rating_cards,
        COALESCE(SUM(pm.pts_assists), 0)         AS rating_assists,
        COALESCE(SUM(pm.pts_starter), 0)         AS rating_starter,
        COALESCE(SUM(pm.pts_mvp), 0)             AS rating_mvp,
        COALESCE(SUM(pm.pts_clean_sheet), 0)     AS rating_clean_sheet,
        COALESCE(SUM(pm.pts_joker), 0)           AS rating_joker,
        COALESCE(AVG(pm.grade), 0)               AS average_grade,
        COALESCE(SUM(pm.goals), 0)               AS goals,
        COALESCE(SUM(pm.assists), 0)             AS assists,
        COALESCE(SUM(pm.pts_cards = ?), 0)       AS cards_yellow_red,
        COALESCE(SUM(pm.pts_cards = ?), 0)       AS cards_red,
        COALESCE(SUM(pm.pts_starter > 0), 0)     AS starter,
        COALESCE(SUM(pm.pts_mvp > 0), 0)         AS mvp,
        COALESCE(SUM(pm.pts_clean_sheet > 0), 0) AS clean_sheet,
        COALESCE(SUM(pm.pts_joker > 0), 0)       AS joker
    FROM player_match pm
    JOIN match m ON m.match_id = pm.match_id
    WHERE pm.player_id = ? AND m.season_id = ?
"""

_AGGREGATE_COLUMNS = [
    "rating_sum", "rating_grade", "rating_goals", "rating_cards", "rating_assists",
    "rating_starter", "rating_mvp", "rating_clean_sheet", "rating_joker",
    "average_grade", "goals", "assists", "cards_yellow_red", "cards_red",
    "starter", "mvp", "clean_sheet", "joker",
]


def aggregate(conn: sqlite3.Connection, player_id: str, season_id: str) -> dict:
    row = conn.execute(
        _AGGREGATE_SQL, (PTS_CARD_YELLOW_RED, PTS_CARD_RED, player_id, season_id)
    ).fetchone()
    values = dict(zip(_AGGREGATE_COLUMNS, row))
    if values["average_grade"] is not None:
        values["average_grade"] = round(values["average_grade"])
    return values


def derive_season(
    conn: sqlite3.Connection, season_id: str, dry_run: bool
) -> dict[str, int]:
    """Legt für eine Saison die fehlenden player_season-Zeilen an. Löscht
    vorher alle bisher abgeleiteten Zeilen dieser Saison, damit ein erneuter
    Lauf nie veraltete Ableitungen stehen lässt -- Payload-Zeilen sind davon
    nie betroffen."""
    fetched_at = utcnow_iso()
    players = candidates(conn, season_id)

    report = {"angelegt": 0, "ohne_verein": 0, "mehrdeutig": 0, "ohne_name": 0}
    rows_to_insert = []
    for player_id in players:
        team_id, ambiguous = determine_team(conn, player_id, season_id)
        if team_id is None:
            report["ohne_verein"] += 1
        if ambiguous:
            report["mehrdeutig"] += 1

        agg = aggregate(conn, player_id, season_id)
        rows_to_insert.append((player_id, season_id, team_id, agg, fetched_at))

        name = conn.execute(
            "SELECT last_name, display_name FROM player WHERE player_id = ?",
            (player_id,),
        ).fetchone()
        if not name or not any(name):
            report["ohne_name"] += 1

    report["angelegt"] = len(rows_to_insert)

    if dry_run:
        return report

    conn.execute("BEGIN")
    try:
        conn.execute(
            "DELETE FROM player_season WHERE season_id = ? AND herkunft = 'abgeleitet'",
            (season_id,),
        )
        for player_id, sid, team_id, agg, fetched_at in rows_to_insert:
            conn.execute(
                """
                INSERT INTO player_season (
                    player_id, season_id, team_id, position, market_value, shirt_number,
                    height, weight, active,
                    rating_sum, rating_grade, rating_goals, rating_cards, rating_assists,
                    rating_starter, rating_mvp, rating_clean_sheet, rating_joker, average_grade,
                    goals, assists, cards_yellow_red, cards_red, starter, mvp, clean_sheet, joker,
                    rating_was_imported, source_fetched_at, herkunft
                ) VALUES (?, ?, ?, NULL, NULL, NULL, NULL, NULL, NULL,
                          ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                          ?, ?, ?, ?, ?, ?, ?, ?,
                          NULL, ?, 'abgeleitet')
                ON CONFLICT (player_id, season_id) DO NOTHING
                """,
                (
                    player_id, sid, team_id,
                    agg["rating_sum"], agg["rating_grade"], agg["rating_goals"],
                    agg["rating_cards"], agg["rating_assists"], agg["rating_starter"],
                    agg["rating_mvp"], agg["rating_clean_sheet"], agg["rating_joker"],
                    agg["average_grade"], agg["goals"], agg["assists"],
                    agg["cards_yellow_red"], agg["cards_red"], agg["starter"],
                    agg["mvp"], agg["clean_sheet"], agg["joker"],
                    fetched_at,
                ),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return report


def run(args: argparse.Namespace) -> int:
    conn = open_db(Path(args.db))
    try:
        seasons = season_ids(conn, args.liga, args.saison)
        if not seasons:
            log.error("Keine passenden Saisons in der Datenbank für die angegebenen Filter.")
            return 1

        totals = collections.Counter()
        for season_id in seasons:
            report = derive_season(conn, season_id, args.dry_run)
            totals.update(report)
            log.info(
                "[%s] %s angelegt=%d ohne_verein=%d mehrdeutig=%d ohne_name=%d",
                "dry-run" if args.dry_run else "derive ",
                season_id,
                report["angelegt"], report["ohne_verein"],
                report["mehrdeutig"], report["ohne_name"],
            )
        log.info(
            "Gesamt: angelegt=%d ohne_verein=%d mehrdeutig=%d ohne_name=%d",
            totals["angelegt"], totals["ohne_verein"],
            totals["mehrdeutig"], totals["ohne_name"],
        )
    finally:
        conn.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liga", type=int, help="Nur diese Liga (1|2|3)")
    parser.add_argument("--saison", type=int, help="Nur diese Saison (Startjahr, z. B. 2025)")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help="Pfad zur SQLite-Datenbank")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Nur Bericht ausgeben, nichts in die Datenbank schreiben",
    )
    parser.add_argument("--verbose", action="store_true", help="Details mitloggen")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
        stream=sys.stdout,
    )
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
