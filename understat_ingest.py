#!/usr/bin/env python3
"""understat-Ingest -- Spieler-pro-Spiel- und Schussebene (PROJECT_CONTEXT.md
Abschnitt 7/8, Ergänzung zur bereits vorhandenen Saison-Aggregat-Anbindung in
kicker.db).

Liest `understat/json/<match_id>.json` (ein File je Spiel, Rohabruf von
understat) und schreibt zwei Tabellen nach `data/understat.db`
(`schema_understat.sql`): `understat_player_match` (eine Zeile je Spieler und
Spiel -- Minuten, Position im Spiel, Tore, xG, Assists, xA, xGChain/Buildup,
Schüsse, Key Passes, Karten) und `understat_shot` (eine Zeile je Schuss --
Minute, Koordinate, xG, Situation, Schusstyp).

Eigene, dritte Datei bewusst getrennt von kicker.db (extern, read-only für
dieses Webtool, siehe db.py) und planner.db (Handeingaben dieses Webtools) --
diese Datei enthält weder das eine noch das andere, sondern von diesem
Skript selbst aus rohen Understat-JSONs abgeleitete Fakten. Verknüpfung zu
kicker-IDs (`pl-k...`) passiert nicht hier, sondern zur Lesezeit über die
TEMP VIEWs in views.sql (über kicker.xref_player/xref_team).

Jedes Spiel wird per Delete+Insert ersetzt (analog db.replace_rows), ein
Zweitlauf ist damit exakt, nicht nur ungefähr -- wichtig, falls understat
nachträglich Zeilen korrigiert (Nachwertungen, siehe PROJECT_CONTEXT.md 3.6).

Beim Bauen gefundener Sonderfall: understat/json/27930.json hat leere
Rosters (als [] statt {} kodiert) und keine Schüsse -- wird übersprungen und
gezählt, nicht als Fehler behandelt.
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from pathlib import Path

log = logging.getLogger("understat.ingest")

SCHEMA_SQL = Path(__file__).parent / "schema_understat.sql"

ROSTER_COLUMNS = [
    "roster_id", "understat_match_id", "understat_player_id", "understat_team_id",
    "h_a", "position", "position_order", "minutes", "goals", "own_goals", "shots",
    "xg", "key_passes", "assists", "xa", "xgchain", "xgbuildup",
    "yellow_card", "red_card", "roster_in", "roster_out",
]

SHOT_COLUMNS = [
    "shot_id", "understat_match_id", "minute", "result", "x", "y", "xg",
    "understat_player_id", "h_a", "situation", "season", "shot_type",
    "player_assisted_name", "last_action",
]


def _int(v) -> int | None:
    if v is None or v == "":
        return None
    return int(float(v))


def _float(v) -> float | None:
    if v is None or v == "":
        return None
    return float(v)


def _zero_to_null(v) -> str | None:
    """roster_in/roster_out sind '0' bei 'keine Ein-/Auswechslung', nicht bei
    Roster-ID 0 -- understat vergibt keine ID 0, '0' ist hier immer der
    Nullwert der Quelle."""
    return None if v in (None, "0", "") else v


def parse_match(match_id: str, payload: dict) -> tuple[list[tuple], list[tuple]]:
    roster_rows: list[tuple] = []
    rosters = payload.get("rosters") or {}
    for side in ("h", "a"):
        side_rows = rosters.get(side)
        if not isinstance(side_rows, dict):
            continue  # Sonderfall 27930.json: leere Liste statt Dict
        for row in side_rows.values():
            roster_rows.append((
                row["id"], match_id, row["player_id"], row["team_id"], row["h_a"],
                row.get("position"), _int(row.get("positionOrder")), _int(row.get("time")),
                _int(row.get("goals")), _int(row.get("own_goals")), _int(row.get("shots")),
                _float(row.get("xG")), _int(row.get("key_passes")), _int(row.get("assists")),
                _float(row.get("xA")), _float(row.get("xGChain")), _float(row.get("xGBuildup")),
                _int(row.get("yellow_card")), _int(row.get("red_card")),
                _zero_to_null(row.get("roster_in")), _zero_to_null(row.get("roster_out")),
            ))

    shot_rows: list[tuple] = []
    shots = payload.get("shots") or {}
    for side in ("h", "a"):
        for s in shots.get(side) or []:
            shot_rows.append((
                s["id"], s.get("match_id", match_id), _int(s.get("minute")), s.get("result"),
                _float(s.get("X")), _float(s.get("Y")), _float(s.get("xG")),
                s.get("player_id"), s.get("h_a"), s.get("situation"), _int(s.get("season")),
                s.get("shotType"), s.get("player_assisted"), s.get("lastAction"),
            ))
    return roster_rows, shot_rows


def replace_match(conn: sqlite3.Connection, match_id: str, roster_rows: list[tuple], shot_rows: list[tuple]) -> None:
    conn.execute("DELETE FROM understat_player_match WHERE understat_match_id = ?", (match_id,))
    conn.execute("DELETE FROM understat_shot WHERE understat_match_id = ?", (match_id,))
    if roster_rows:
        conn.executemany(
            f"INSERT INTO understat_player_match ({', '.join(ROSTER_COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in ROSTER_COLUMNS)})",
            roster_rows,
        )
    if shot_rows:
        conn.executemany(
            f"INSERT INTO understat_shot ({', '.join(SHOT_COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in SHOT_COLUMNS)})",
            shot_rows,
        )


def ingest(json_dir: Path, db_path: Path, only_new: bool, limit: int | None) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL.read_text())

    existing_ids: set[str] = set()
    if only_new:
        existing_ids = {r[0] for r in conn.execute("SELECT DISTINCT understat_match_id FROM understat_player_match")}

    files = sorted(json_dir.glob("*.json"))
    if limit:
        files = files[:limit]

    n_done = n_skipped_existing = n_skipped_empty = 0
    n_roster_total = n_shot_total = 0
    for i, f in enumerate(files, 1):
        match_id = f.stem
        if only_new and match_id in existing_ids:
            n_skipped_existing += 1
            continue
        payload = json.loads(f.read_text())
        roster_rows, shot_rows = parse_match(match_id, payload)
        if not roster_rows and not shot_rows:
            log.warning("Spiel %s: keine Rosters/Schüsse in der Quelle -- übersprungen", match_id)
            n_skipped_empty += 1
            continue
        replace_match(conn, match_id, roster_rows, shot_rows)
        n_done += 1
        n_roster_total += len(roster_rows)
        n_shot_total += len(shot_rows)
        if i % 200 == 0:
            conn.commit()
            log.info("... %d/%d Files verarbeitet", i, len(files))
    conn.commit()

    log.info(
        "Fertig: %d Spiele geschrieben (%d Roster-Zeilen, %d Schüsse), %d bereits vorhanden übersprungen, %d ohne Daten übersprungen",
        n_done, n_roster_total, n_shot_total, n_skipped_existing, n_skipped_empty,
    )
    conn.close()


def validate(db_path: Path, kicker_db_path: Path) -> None:
    """Vergleicht die aus den Spielzeilen aggregierten Minuten/Tore/xG/Assists
    je Spieler-Saison gegen kicker.understat_player_season -- schreibt
    nichts, meldet nur Abweichungen. Belegt, dass die neue Granularität zu
    den bereits vorhandenen Saison-Aggregaten passt."""
    # uri=True auf der Hauptverbindung ist notwendig, damit SQLite den
    # "file:...?mode=ro"-URI im ATTACH als URI statt als wörtlichen
    # Dateinamen interpretiert (siehe db.py, dort dasselbe Muster).
    conn = sqlite3.connect(f"file:{db_path.resolve()}", uri=True)
    conn.execute("ATTACH DATABASE ? AS kicker", (f"file:{kicker_db_path.resolve()}?mode=ro",))

    # season steckt nicht direkt in understat_player_match, sondern kommt über
    # kicker.understat_match.season herein.
    rows = conn.execute("""
        SELECT agg.understat_player_id, agg.season,
               agg.minutes_sum, ups.time,
               agg.goals_sum, ups.goals,
               agg.assists_sum, ups.assists,
               ROUND(agg.xg_sum, 3), ROUND(ups.xg, 3)
        FROM (
            SELECT upm.understat_player_id AS understat_player_id, um.season AS season,
                   SUM(upm.minutes) AS minutes_sum, SUM(upm.goals) AS goals_sum,
                   SUM(upm.assists) AS assists_sum, SUM(upm.xg) AS xg_sum
            FROM understat_player_match upm
            JOIN kicker.understat_match um ON um.understat_match_id = upm.understat_match_id
            GROUP BY upm.understat_player_id, um.season
        ) agg
        JOIN kicker.understat_player_season ups
             ON ups.understat_player_id = agg.understat_player_id AND ups.season = agg.season
    """).fetchall()

    n_checked = len(rows)
    n_mismatch = 0
    for pid, season, min_a, min_b, g_a, g_b, as_a, as_b, xg_a, xg_b in rows:
        # Kleine Toleranz: understat_player_season summiert teamübergreifend bei
        # Wintertransfers (team_title kommagetrennt, PROJECT_CONTEXT.md 7) --
        # aus Spielzeilen aggregiert ist das identisch, keine Toleranz nötig
        # für minutes/goals/assists (Integer); xG mit Rundungstoleranz.
        if min_a != min_b or g_a != g_b or as_a != as_b or abs((xg_a or 0) - (xg_b or 0)) > 0.05:
            n_mismatch += 1
            log.warning(
                "Abweichung Spieler %s Saison %s: minutes %s/%s goals %s/%s assists %s/%s xg %s/%s",
                pid, season, min_a, min_b, g_a, g_b, as_a, as_b, xg_a, xg_b,
            )
    log.info("Validierung: %d Spieler-Saisons geprüft, %d Abweichungen", n_checked, n_mismatch)
    conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json-dir", type=Path, default=Path("understat/json"))
    parser.add_argument("--db", type=Path, default=Path("data/understat.db"))
    parser.add_argument("--kicker-db", type=Path, default=Path("data/kicker.db"))
    parser.add_argument("--only-new", action="store_true", help="Bereits vorhandene Match-IDs überspringen (Default: alle ersetzen)")
    parser.add_argument("--validate", action="store_true", help="Nur gegen kicker.understat_player_season prüfen, nichts schreiben")
    parser.add_argument("--limit", type=int, default=None, help="Nur die ersten n Files verarbeiten (Testlauf)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.validate:
        if not args.db.exists():
            log.error("%s existiert nicht -- erst ingesten", args.db)
            return 1
        validate(args.db, args.kicker_db)
        return 0

    if not args.json_dir.is_dir():
        log.error("%s existiert nicht", args.json_dir)
        return 1

    ingest(args.json_dir, args.db, args.only_new, args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
