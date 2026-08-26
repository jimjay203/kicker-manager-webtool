#!/usr/bin/env python3
"""LigaInsider-Bestätigen (Stufe 4 der 4-Stufen-Pipeline, PROJECT_CONTEXT.md 5.1).

Weder Scraper noch Extraktion schreiben je direkt in annotation -- das
passiert ausschließlich hier, nach expliziter Bestätigung (auch über die
API, siehe backend/routers/news_queue.py, das accept()/suggest_matches()
direkt aus diesem Modul importiert). Erstkontakt mit einem
LigaInsider-Spieler braucht eine Namens-/Vereins-Zuordnung zu `pl-k...`
(xref_player, quelle='ligainsider'); danach ist die numerische
LigaInsider-ID stabil und jede weitere Meldung desselben Spielers braucht
keine erneute Bestätigung der Zuordnung mehr, nur noch der Status selbst.

    python3 ligainsider_confirm.py --list
    python3 ligainsider_confirm.py --accept ID --player pl-k...
    python3 ligainsider_confirm.py --accept-suggested --min-confidence 0.9
"""
from __future__ import annotations

import argparse
import sys
import unicodedata
from datetime import datetime, timezone

import pandas as pd

import db


def normalize_name(name: str) -> str:
    # pandas gibt fehlende Werte in Object-Spalten je nach Version/Dtype als
    # None ODER als float('nan') zurück (kein reines "name or ''" möglich,
    # nan ist wahrheitswertig True) -- deshalb expliziter Typ-Check.
    if not isinstance(name, str):
        name = ""
    nfkd = unicodedata.normalize("NFKD", name)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).casefold().strip()


def suggest_matches(conn) -> pd.DataFrame:
    """Für jede unbestätigte Meldung ohne bestehendes xref_player einen
    Namens-/Vereins-Vorschlag. Verein wird nur als grober Textvergleich
    genutzt (LigaInsider-Vereinsnamen unterscheiden sich von kickers Namen,
    z.B. 'FC Bayern München' vs. 'Bayern München') -- deshalb Konfidenz nie
    über 0.8, anders als bei der ID-basierten understat-Verknüpfung."""
    pending = pd.read_sql_query(
        """
        SELECT m.id AS meldung_id, m.player_extern, m.spieler_name, m.team_extern
        FROM ligainsider.meldung m
        WHERE m.quelle = 'ligainsider' AND m.verarbeitet = 0
          AND NOT EXISTS (
              SELECT 1 FROM ligainsider.xref_player xp
              WHERE xp.quelle = 'ligainsider' AND xp.externe_id = m.player_extern
          )
        """,
        conn,
    )
    if pending.empty:
        return pending.assign(suggested_player_id=None, confidence=None)

    players = pd.read_sql_query(
        """
        SELECT ps.player_id, t.name AS team_name,
               COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name
        FROM kicker.player_season ps
        JOIN kicker.season s ON s.season_id = ps.season_id
        JOIN kicker.player p ON p.player_id = ps.player_id
        LEFT JOIN kicker.team t ON t.team_id = ps.team_id
        WHERE s.jahr = 2026
        """,
        conn,
    )
    players["norm_name"] = players["name"].apply(normalize_name)
    players["norm_team"] = players["team_name"].apply(normalize_name)

    def find(row) -> tuple[str | None, float]:
        target_name = normalize_name(row["spieler_name"])
        target_team = normalize_name(row["team_extern"])
        cands = players[players["norm_name"] == target_name]
        if len(cands) == 1:
            return cands.iloc[0]["player_id"], 0.8
        if len(cands) > 1:
            team_match = cands[cands["norm_team"].apply(lambda t: bool(t) and (t in target_team or target_team in t))]
            if len(team_match) == 1:
                return team_match.iloc[0]["player_id"], 0.75
            return None, 0.0
        return None, 0.0

    results = pending.apply(find, axis=1, result_type="expand")
    pending["suggested_player_id"] = results[0]
    pending["confidence"] = results[1]
    return pending


def verknuepfe(conn, player_extern: str, player_id: str, method: str = "manuell",
               konfidenz: int | None = None) -> None:
    """Nur die ID-Zuordnung kicker <-> LigaInsider schreiben, ohne
    Statusmeldung. Bewusst getrennt von `accept()`: die Verknüpfung ist eine
    reine Stammdaten-Zuordnung und wird auch dort gebraucht, wo es gar keine
    Meldung gibt -- etwa für Spieler aus den Kaderseiten
    (`ligainsider_kader_ingest.py`), die nie verletzt gemeldet wurden. Vorher
    steckte beides in `accept()` und war deshalb ohne `meldung_id` nicht
    nutzbar."""
    conn.execute(
        """
        INSERT INTO ligainsider.xref_player (player_id, quelle, externe_id, methode, konfidenz)
        VALUES (?, 'ligainsider', ?, ?, ?)
        ON CONFLICT (player_id, quelle) DO UPDATE SET
            externe_id = excluded.externe_id, methode = excluded.methode,
            konfidenz = excluded.konfidenz
        """,
        (player_id, player_extern, method, konfidenz if konfidenz is not None
         else (80 if method == "manuell" else 70)),
    )


def accept(conn, meldung_id: int, player_id: str, method: str = "manuell") -> None:
    row = conn.execute(
        "SELECT player_extern, status_code, grund FROM ligainsider.meldung WHERE id = ?", (meldung_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"Meldung {meldung_id} nicht gefunden")
    player_extern, status_code, grund = row
    now = datetime.now(timezone.utc).isoformat()

    verknuepfe(conn, player_extern, player_id, method)

    # Historisierung: alte 'aktuelle' Zeile schließen, neue anlegen (schema_planner.sql).
    conn.execute(
        "UPDATE annotation SET gueltig_bis = ? WHERE entity_typ='player' AND entity_id=? AND schluessel='ligainsider_status' AND gueltig_bis IS NULL",
        (now, player_id),
    )
    cur = conn.execute(
        """
        INSERT INTO annotation
            (entity_typ, entity_id, schluessel, wert, konfidenz, gueltig_ab, gueltig_bis, quelle, notiz, erfasst_am)
        VALUES ('player', ?, 'ligainsider_status', ?, NULL, ?, NULL, 'ligainsider', ?, ?)
        """,
        (player_id, f"{status_code}|{grund or ''}", now, f"meldung_id={meldung_id}", now),
    )
    conn.execute(
        "UPDATE ligainsider.meldung SET verarbeitet = 1, annotation_id = ? WHERE id = ?",
        (cur.lastrowid, meldung_id),
    )
    conn.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="Offene Meldungen mit Zuordnungsvorschlag anzeigen")
    parser.add_argument("--accept", type=int, help="Meldung-ID bestätigen (mit --player)")
    parser.add_argument("--player", help="kicker player_id für --accept")
    parser.add_argument("--accept-suggested", action="store_true", help="Alle Vorschläge ab --min-confidence automatisch bestätigen")
    parser.add_argument("--min-confidence", type=float, default=0.9)
    args = parser.parse_args()

    conn = db.get_connection()

    if args.list:
        suggestions = suggest_matches(conn)
        already_mapped = pd.read_sql_query(
            """
            SELECT m.id AS meldung_id, m.spieler_name, m.team_extern, m.status_code, m.grund, xp.player_id
            FROM ligainsider.meldung m
            JOIN ligainsider.xref_player xp ON xp.quelle='ligainsider' AND xp.externe_id = m.player_extern
            WHERE m.quelle='ligainsider' AND m.verarbeitet = 0
            """,
            conn,
        )
        with pd.option_context("display.max_rows", None, "display.width", 160):
            if not already_mapped.empty:
                print("=== Bereits zugeordnet, direkt bestätigbar ===")
                print(already_mapped.to_string(index=False))
            if not suggestions.empty:
                print("\n=== Noch keine Zuordnung, Vorschlag ===")
                print(suggestions.to_string(index=False))
        return 0

    if args.accept is not None:
        if not args.player:
            print("--accept braucht --player pl-k...", file=sys.stderr)
            return 1
        accept(conn, args.accept, args.player)
        print(f"Meldung {args.accept} -> {args.player} bestätigt.")
        return 0

    if args.accept_suggested:
        suggestions = suggest_matches(conn)
        confident = suggestions[suggestions["confidence"] >= args.min_confidence]
        for _, r in confident.iterrows():
            accept(conn, int(r["meldung_id"]), r["suggested_player_id"], method="name+verein")
        print(f"{len(confident)} Meldungen automatisch bestätigt (Konfidenz >= {args.min_confidence}).")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
