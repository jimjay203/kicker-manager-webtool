#!/usr/bin/env python3
"""Validierung der kicker-Managerspiel-Ingest-Datenbank.

Reine Lese-Prüfungen gegen eine bereits befüllte SQLite-Datenbank.
Kein Ingest, keine Auswertung im Sinne der Analyse-Schicht — nur
strukturelle/inhaltliche Konsistenzprüfungen der Rohdaten.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from kicker_ingest import DEFAULT_DB_PATH

# Erwartetes Punktesystem (Aufgabenstellung). Wird pro Saison gegen die
# tatsächlichen Daten geprüft, nicht blind vorausgesetzt.
EXPECTED_STARTER = 4
EXPECTED_BENCH_USED = 2
EXPECTED_ASSIST = 2
EXPECTED_MVP = 3
EXPECTED_CLEAN_SHEET = 2
EXPECTED_CARD_YELLOW_RED = -3
EXPECTED_CARD_RED = -6
EXPECTED_GOAL_BY_POSITION = {"DEFENDER": 5, "MIDFIELDER": 4, "FORWARD": 3}


def check_scoring_rules(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    print("\n=== 1. Punktesystem, pro Saison ===")
    violations = 0
    seasons = _season_ids(conn, season_filter)
    for season_id in seasons:
        print(f"-- {season_id} --")

        # Notenformel: pts_grade == (350 - grade) / 50 * 2 für alle Zeilen mit Note.
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.grade, pm.pts_grade
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ? AND pm.grade IS NOT NULL
            """,
            (season_id,),
        ).fetchall()
        bad_grade = [
            r for r in rows
            if r[3] != round((350 - r[2]) / 50 * 2)
        ]
        _report(f"Notenformel (350-grade)/50*2", len(rows), bad_grade, limit)
        violations += len(bad_grade)

        # Komponentensumme == points
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.points,
                   COALESCE(pts_grade,0)+COALESCE(pts_goals,0)+COALESCE(pts_cards,0)
                   +COALESCE(pts_assists,0)+COALESCE(pts_starter,0)+COALESCE(pts_mvp,0)
                   +COALESCE(pts_joker,0)+COALESCE(pts_clean_sheet,0) AS sumcomp
            FROM player_match pm JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ?
            """,
            (season_id,),
        ).fetchall()
        bad_sum = [r for r in rows if r[2] != r[3]]
        _report("Komponentensumme == points", len(rows), bad_sum, limit)
        violations += len(bad_sum)

        # Startelf +4
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.pts_starter
            FROM player_match pm JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ? AND pm.status = 'STARTER'
            """,
            (season_id,),
        ).fetchall()
        bad = [r for r in rows if r[2] != EXPECTED_STARTER]
        _report(f"Startelf pts_starter=={EXPECTED_STARTER}", len(rows), bad, limit)
        violations += len(bad)

        # Einwechslung (BENCH mit Note, d.h. eingesetzt) +2 -- als pts_joker verbucht,
        # nicht pts_starter (der bleibt bei Einwechslungen 0).
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.pts_joker
            FROM player_match pm JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ? AND pm.status = 'BENCH' AND pm.grade IS NOT NULL
            """,
            (season_id,),
        ).fetchall()
        bad = [r for r in rows if r[2] != EXPECTED_BENCH_USED]
        _report(f"Einwechslung pts_joker=={EXPECTED_BENCH_USED}", len(rows), bad, limit)
        violations += len(bad)

        # Assist +2
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.assists, pm.pts_assists
            FROM player_match pm JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ? AND pm.assists > 0
            """,
            (season_id,),
        ).fetchall()
        bad = [r for r in rows if r[3] != r[2] * EXPECTED_ASSIST]
        _report(f"Assist {EXPECTED_ASSIST}/Stück", len(rows), bad, limit)
        violations += len(bad)

        # MVP
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.pts_mvp
            FROM player_match pm JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ? AND pm.pts_mvp != 0
            """,
            (season_id,),
        ).fetchall()
        bad = [r for r in rows if r[2] != EXPECTED_MVP]
        _report(f"MVP pts_mvp==0 oder {EXPECTED_MVP}", len(rows), bad, limit)
        violations += len(bad)

        # Zu Null, nur Torhüter
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.pts_clean_sheet, ps.position
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            LEFT JOIN player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
            WHERE m.season_id = ? AND pm.pts_clean_sheet != 0
            """,
            (season_id,),
        ).fetchall()
        unknown_position = [r for r in rows if r[3] is None]
        bad = [r for r in rows if r[3] is not None and (r[2] != EXPECTED_CLEAN_SHEET or r[3] != "GOALKEEPER")]
        _report(f"Zu Null nur GOALKEEPER, +{EXPECTED_CLEAN_SHEET}", len(rows) - len(unknown_position), bad, limit)
        if unknown_position:
            print(f"   Hinweis: {len(unknown_position)} Zu-Null-Boni von Spielern ohne player_season (Position unbekannt), nicht geprüft")
        violations += len(bad)

        # Karten
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.pts_cards
            FROM player_match pm JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ? AND pm.pts_cards != 0
            """,
            (season_id,),
        ).fetchall()
        bad = [r for r in rows if r[2] not in (EXPECTED_CARD_YELLOW_RED, EXPECTED_CARD_RED)]
        _report(f"Karten ∈ {{{EXPECTED_CARD_YELLOW_RED},{EXPECTED_CARD_RED}}}", len(rows), bad, limit)
        violations += len(bad)

        # Tore nach Position
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, pm.goals, pm.pts_goals, ps.position
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            LEFT JOIN player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
            WHERE m.season_id = ? AND pm.goals > 0
            """,
            (season_id,),
        ).fetchall()
        bad = []
        gk_goals = []
        unknown_position = []
        for r in rows:
            _, _, goals, pts_goals, position = r
            if position == "GOALKEEPER":
                gk_goals.append(r)  # nicht in der Spezifikation, gesondert ausweisen
                continue
            if position is None:
                # Kein player_season-Datensatz (z. B. inzwischen aus der Liga
                # verschwundener Spieler) -- Position unbekannt, keine
                # Regelverletzung, nur gesondert ausweisen.
                unknown_position.append(r)
                continue
            expected = EXPECTED_GOAL_BY_POSITION.get(position)
            if expected is None or pts_goals != goals * expected:
                bad.append(r)
        _report("Tore nach Position (5/4/3 für ABW/MF/ST)", len(rows) - len(gk_goals) - len(unknown_position), bad, limit)
        if gk_goals:
            print(f"   Hinweis: {len(gk_goals)} Torhüter-Tore beobachtet (nicht in Spezifikation, nur informativ)")
        if unknown_position:
            print(f"   Hinweis: {len(unknown_position)} Tore von Spielern ohne player_season (Position unbekannt), nicht geprüft")
        violations += len(bad)

    return violations


def check_rating_sum(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    print("\n=== 2. Summenprüfung SUM(points) vs. rating_sum ===")
    violations = 0
    seasons = _season_ids(conn, season_filter)
    for season_id in seasons:
        total_matches, finished_matches = conn.execute(
            "SELECT COUNT(*), SUM(state='FINISHED') FROM match WHERE season_id = ?",
            (season_id,),
        ).fetchone()
        if total_matches == 0 or finished_matches != total_matches:
            print(f"-- {season_id}: nicht abgeschlossen ({finished_matches}/{total_matches} Spiele FINISHED), nicht prüfbar --")
            continue

        # rating_sum kann noch die Vorsaison spiegeln, wenn der Abruf vor
        # Saisonstart erfolgte. Prüfbar nur, wenn source_fetched_at nach dem
        # letzten Anstoß der Saison liegt.
        (last_kickoff,) = conn.execute(
            "SELECT MAX(kickoff_utc) FROM match WHERE season_id = ?", (season_id,)
        ).fetchone()

        rows = conn.execute(
            """
            SELECT ps.player_id, ps.rating_sum, ps.source_fetched_at,
                   (SELECT COALESCE(SUM(pm.points), 0) FROM player_match pm
                    JOIN match m ON m.match_id = pm.match_id
                    WHERE m.season_id = ps.season_id AND pm.player_id = ps.player_id) AS summed
            FROM player_season ps
            WHERE ps.season_id = ? AND ps.rating_grade IS NOT NULL
            """,
            (season_id,),
        ).fetchall()

        stale = [r for r in rows if last_kickoff and r[2] < last_kickoff]
        checkable = [r for r in rows if not (last_kickoff and r[2] < last_kickoff)]
        bad = [r for r in checkable if r[1] != r[3]]
        print(
            f"-- {season_id}: {len(checkable)} prüfbar, {len(stale)} übersprungen "
            f"(source_fetched_at vor Saisonende), {len(bad)} Abweichungen --"
        )
        for r in bad[:limit]:
            print(f"   {r[0]}: rating_sum={r[1]} sum(points)={r[3]}")
        violations += len(bad)

    return violations


def check_club_drift(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    print("\n=== 3. Vereins-Drift ===")
    seasons = _season_ids(conn, season_filter)
    violations = 0
    missing_ps = 0
    for season_id in seasons:
        rows = conn.execute(
            """
            SELECT pm.player_id, pm.match_id, ps.team_id, m.home_team_id, m.guest_team_id
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            LEFT JOIN player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
            WHERE m.season_id = ?
            """,
            (season_id,),
        ).fetchall()
        no_ps = [r for r in rows if r[2] is None and r[3] is not None]
        drift = [r for r in rows if r[2] is not None and r[2] not in (r[3], r[4])]
        missing_ps += len(no_ps)
        violations += len(drift)
        print(f"-- {season_id}: {len(no_ps)} ohne player_season, {len(drift)} Vereins-Drift --")
        for r in drift[:limit]:
            print(f"   {r[0]} @ {r[1]}: team_id={r[2]} nicht in ({r[3]}, {r[4]})")
    return violations + missing_ps


def check_completeness(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    print("\n=== 4. Vollständigkeit ===")
    violations = 0
    seasons = _season_ids(conn, season_filter)
    for season_id in seasons:
        (n_teams,) = conn.execute(
            "SELECT COUNT(DISTINCT team_id) FROM player_season WHERE season_id = ? AND team_id IS NOT NULL",
            (season_id,),
        ).fetchone()
        expected_per_matchday = n_teams // 2 if n_teams else None

        rows = conn.execute(
            "SELECT matchday, COUNT(*) FROM match WHERE season_id = ? GROUP BY matchday",
            (season_id,),
        ).fetchall()
        short = [r for r in rows if expected_per_matchday and r[1] != expected_per_matchday]

        no_players = conn.execute(
            """
            SELECT m.match_id FROM match m
            WHERE m.season_id = ? AND m.state = 'FINISHED'
              AND NOT EXISTS (SELECT 1 FROM player_match pm WHERE pm.match_id = m.match_id)
            """,
            (season_id,),
        ).fetchall()

        no_result = conn.execute(
            "SELECT match_id FROM match WHERE season_id = ? AND state = 'FINISHED' AND home_score IS NULL",
            (season_id,),
        ).fetchall()

        print(
            f"-- {season_id}: {len(short)} Spieltage mit falscher Spielzahl "
            f"(erwartet {expected_per_matchday}), {len(no_players)} FINISHED-Spiele ohne Spielerzeilen, "
            f"{len(no_result)} FINISHED ohne Ergebnis --"
        )
        for r in short[:limit]:
            print(f"   Spieltag {r[0]}: {r[1]} Spiele")
        for r in no_players[:limit]:
            print(f"   {r[0]}: keine player_match-Zeilen")
        for r in no_result[:limit]:
            print(f"   {r[0]}: FINISHED aber home_score NULL")
        violations += len(short) + len(no_players) + len(no_result)
    return violations


def check_starting_eleven(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    print("\n=== 5. Startelf-Konsistenz (11 STARTER je Spiel und Verein) ===")
    seasons = _season_ids(conn, season_filter)
    violations = 0
    for season_id in seasons:
        # Zuerst je Spiel prüfen, ob überhaupt alle 22 STARTER einem player_season
        # zugeordnet werden können (Spieler ohne player_season -- z. B.
        # inzwischen aus der Liga verschwunden -- lassen sich keinem Verein
        # zuordnen und würden die Team-Gruppierung sonst stillschweigend verzerren).
        unassignable = conn.execute(
            """
            SELECT pm.match_id, COUNT(*)
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            LEFT JOIN player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
            WHERE m.season_id = ? AND pm.status = 'STARTER' AND m.state = 'FINISHED' AND ps.team_id IS NULL
            GROUP BY pm.match_id
            """,
            (season_id,),
        ).fetchall()
        unassignable_matches = {r[0] for r in unassignable}

        rows = conn.execute(
            """
            SELECT pm.match_id, ps.team_id, COUNT(*)
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            JOIN player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
            WHERE m.season_id = ? AND pm.status = 'STARTER' AND m.state = 'FINISHED'
                AND pm.match_id NOT IN ({})
            GROUP BY pm.match_id, ps.team_id
            """.format(",".join("?" * len(unassignable_matches)) or "NULL"),
            (season_id, *unassignable_matches),
        ).fetchall()
        bad = [r for r in rows if r[2] != 11]
        print(
            f"-- {season_id}: {len(bad)} Spiel/Verein-Kombinationen != 11 Startelf-Zeilen, "
            f"{len(unassignable_matches)} Spiele nicht prüfbar (Starter ohne player_season) --"
        )
        for r in bad[:limit]:
            print(f"   {r[0]} / {r[1]}: {r[2]} STARTER")
        violations += len(bad)
    return violations


def check_roster_gaps(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    """Prüft die dokumentierte Falle: die kicker-Saisondatei ist eine
    Registrierungs-Momentaufnahme, kein historischer Kader -- ein Verein,
    der zwischen zwei Saisons die Liga wechselt, verschwindet mit seinem
    kompletten Kader aus der Datei der alten Saison, obwohl player_match
    seine Einsätze vollständig enthält. kicker_derive_player_season.py
    füllt diese Lücke; nach einem vollständigen Lauf muss diese Prüfung 0
    Verstöße melden. Wächst die Zahl wieder, ist eine neue Saison
    importiert und die Ableitung noch nicht nachgezogen."""
    print("\n=== 6. Kaderlücken (Ligawechsler ohne player_season) ===")
    violations = 0
    seasons = _season_ids(conn, season_filter)
    for season_id in seasons:
        teams_without_roster = conn.execute(
            """
            SELECT DISTINCT t.team_id, t.name
            FROM (
                SELECT home_team_id AS team_id FROM match WHERE season_id = ?
                UNION
                SELECT guest_team_id AS team_id FROM match WHERE season_id = ?
            ) AS mt
            JOIN team t ON t.team_id = mt.team_id
            WHERE mt.team_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM player_season ps
                  WHERE ps.season_id = ? AND ps.team_id = mt.team_id
              )
            """,
            (season_id, season_id, season_id),
        ).fetchall()

        players_without_roster = conn.execute(
            """
            SELECT DISTINCT pm.player_id
            FROM player_match pm
            JOIN match m ON m.match_id = pm.match_id
            WHERE m.season_id = ?
              AND pm.player_id NOT IN (
                  SELECT player_id FROM player_season WHERE season_id = ?
              )
            """,
            (season_id, season_id),
        ).fetchall()

        print(
            f"-- {season_id}: {len(teams_without_roster)} Vereine mit Spielen ohne Kaderzeile, "
            f"{len(players_without_roster)} Spieler mit Einsätzen ohne Kaderzeile --"
        )
        for r in teams_without_roster[:limit]:
            print(f"   Verein ohne Kaderzeile: {r[0]} {r[1] or ''}")
        for r in players_without_roster[:limit]:
            print(f"   Spieler ohne Kaderzeile: {r[0]}")
        violations += len(teams_without_roster) + len(players_without_roster)
    return violations


def check_kaderbasis_abdeckung(conn: sqlite3.Connection, season_filter: str | None, limit: int) -> int:
    """Prüft die Vollständigkeit der vorberechneten Kaderbau-Grundlage
    (`optimizer_kaderbasis.py`): deckt `kader_kandidat` wirklich alle
    Liga-1-Spieler der Zielsaison ab, und enthält `torwart_trio` wirklich
    JEDEN Verein mit mindestens drei Torhütern?

    Warum das eine eigene Prüfung wert ist: ein Trio-Sweep beim Kaderbau
    hat real nur 5 von 18 möglichen Vereinen geprüft, weil die
    Kandidatenliste von Hand getippt statt aus den Daten erzeugt wurde --
    unter den übersehenen war das günstigste Trio überhaupt. Eine
    unvollständige Aufzählung fällt sonst niemandem auf, weil das Ergebnis
    trotzdem plausibel aussieht. Diese Prüfung macht sie sichtbar.

    Öffnet planner.db separat: die anderen Prüfungen arbeiten auf
    kicker.db, die vorberechneten Tabellen liegen aber in planner.db
    (Trennung siehe db.py)."""
    print("\n=== 7. Abdeckung der Kaderbau-Grundlage (planner.db) ===")
    planner_path = os.getenv("PLANNER_DB_PATH", "data/planner.db")
    if not Path(planner_path).exists():
        print(f"   planner.db nicht gefunden ({planner_path}) -- übersprungen")
        return 0
    p = sqlite3.connect(planner_path)
    try:
        tabellen = {r[0] for r in p.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if not {"kader_kandidat", "torwart_trio"} <= tabellen:
            print("   kader_kandidat/torwart_trio fehlen -- optimizer_kaderbasis.py noch nicht gelaufen")
            return 0

        violations = 0
        for season_id, in p.execute("SELECT DISTINCT season_id FROM kader_kandidat").fetchall():
            if season_filter and season_id != season_filter:
                continue
            liga = conn.execute("SELECT liga FROM season WHERE season_id = ?", (season_id,)).fetchone()
            liga = liga[0] if liga else 1

            erwartet = {r[0] for r in conn.execute(
                "SELECT player_id FROM player_season WHERE season_id = ? AND market_value > 0",
                (season_id,)).fetchall()}
            vorhanden = {r[0] for r in p.execute(
                "SELECT player_id FROM kader_kandidat WHERE season_id = ?", (season_id,)).fetchall()}
            fehlend = erwartet - vorhanden
            print(f"-- {season_id}: kader_kandidat {len(vorhanden)}/{len(erwartet)} Spieler --")
            for pid in list(fehlend)[:limit]:
                print(f"   fehlt in kader_kandidat: {pid}")
            violations += len(fehlend)

            # Vereine mit >=3 Torhuetern laut kicker.db gegen torwart_trio
            moeglich = {r[0] for r in conn.execute(
                """
                SELECT team_id FROM player_season
                WHERE season_id = ? AND position = 'GOALKEEPER' AND market_value > 0
                  AND team_id IS NOT NULL
                GROUP BY team_id HAVING COUNT(*) >= 3
                """, (season_id,)).fetchall()}
            erfasst = {r[0] for r in p.execute(
                "SELECT team_id FROM torwart_trio WHERE season_id = ?", (season_id,)).fetchall()}
            fehlende_trios = moeglich - erfasst
            status = "vollständig" if not fehlende_trios else "UNVOLLSTÄNDIG"
            print(f"   torwart_trio {len(erfasst)}/{len(moeglich)} Vereine ({status})")
            for tid in list(fehlende_trios)[:limit]:
                print(f"   fehlt in torwart_trio: {tid}")
            violations += len(fehlende_trios)

            # LigaInsider-Verknüpfung: bewusst KEIN harter Verstoß -- eine
            # 100%-Quote ist nicht erreichbar (einzelne Spieler stehen bei
            # LigaInsider unter abweichendem Namen oder gar nicht). Gemeldet
            # wird sie trotzdem, damit ein Rückfall auffällt: vor dem Aufbau
            # über die Kaderseiten lag sie bei 51%, danach bei 92%.
            li_pfad = Path(os.getenv("LIGAINSIDER_DB_PATH", "data/ligainsider.db"))
            if li_pfad.exists():
                li = sqlite3.connect(li_pfad)
                try:
                    verknuepft = {r[0] for r in li.execute(
                        "SELECT player_id FROM xref_player WHERE quelle = 'ligainsider'").fetchall()}
                finally:
                    li.close()
                treffer = len(erwartet & verknuepft)
                quote = treffer / len(erwartet) * 100 if erwartet else 0
                hinweis = "" if quote >= 85 else "  <- unter 85%, ligainsider_kader_ingest.py laufen lassen"
                print(f"   LigaInsider-Verknüpfung {treffer}/{len(erwartet)} ({quote:.0f} %){hinweis}")
        return violations
    finally:
        p.close()


def _season_ids(conn: sqlite3.Connection, season_filter: str | None) -> list[str]:
    if season_filter:
        return [season_filter]
    return [r[0] for r in conn.execute("SELECT season_id FROM season ORDER BY season_id").fetchall()]


def _report(label: str, total: int, bad: list, limit: int) -> None:
    print(f"   {label}: {len(bad)}/{total} Verstöße")
    for r in bad[:limit]:
        print(f"      {r}")


CHECKS = {
    "1": check_scoring_rules,
    "2": check_rating_sum,
    "3": check_club_drift,
    "4": check_completeness,
    "5": check_starting_eleven,
    "6": check_roster_gaps,
    "7": check_kaderbasis_abdeckung,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=DEFAULT_DB_PATH)
    parser.add_argument("--liga", type=int, help="Nur diese Liga (informativ, filtert über --saison hinaus nicht zusätzlich)")
    parser.add_argument("--saison", type=int, help="Nur diese Saison (Startjahr)")
    parser.add_argument("--check", default="1,2,3,4,5,6", help="Kommagetrennte Liste auszuführender Prüfungen")
    parser.add_argument("--limit", type=int, default=20, help="Max. Beispielzeilen je Prüfung")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)

    season_filter = None
    if args.saison is not None:
        query = "SELECT season_id FROM season WHERE jahr = ?"
        params: tuple = (args.saison,)
        if args.liga is not None:
            query += " AND liga = ?"
            params += (args.liga,)
        rows = conn.execute(query, params).fetchall()
        if len(rows) != 1:
            print(f"--saison {args.saison} (--liga {args.liga}) ergibt {len(rows)} Treffer, erwarte genau 1", file=sys.stderr)
            return 2
        season_filter = rows[0][0]

    total_violations = 0
    for key in args.check.split(","):
        key = key.strip()
        if key not in CHECKS:
            print(f"Unbekannte Prüfung: {key}", file=sys.stderr)
            return 2
        total_violations += CHECKS[key](conn, season_filter, args.limit)

    print(f"\n=== Gesamt: {total_violations} Verstöße ===")
    conn.close()
    return 1 if total_violations else 0


if __name__ == "__main__":
    sys.exit(main())
