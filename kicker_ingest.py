#!/usr/bin/env python3
"""Ingest-Pipeline für kicker-Managerspiel-Daten nach SQLite.

Portiert aus dem separaten Ingest-Repo (kicker-manager, `kmgr.ingest.kicker`)
in dieses Webtool-Repo, weil das andere Repo bald gelöscht wird -- dieses
Werkzeug soll `kicker.db` künftig selbst aktualisieren können, nicht mehr
nur lesend anhängen. Nur Ingest -- keine Auswertung, keine Prognose, keine
Optimierung (die liegen in analysis_price_residuals.py/analysis_points_forecast.py).

Sicherheitsnetz (Backup vor jedem Lauf, Plausibilitätsprüfung gegen den
bekannten Vorsaison-Spiegel-Umbruch) in kicker_ingest_safety.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

import kicker_ingest_safety as safety

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_DB_PATH = os.getenv("KICKER_DB_PATH", str(REPO_ROOT / "data" / "kicker.db"))
DEFAULT_SOURCES_TOML = str(REPO_ROOT / "kicker_sources.toml")
SCHEMA_PATH = REPO_ROOT / "schema_kicker.sql"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
MIN_REQUEST_INTERVAL = 1.0  # Sekunden, Höflichkeitspause zwischen Requests
RETRY_DELAYS = (1, 2, 4, 8)  # Sekunden, exponentielles Backoff
REQUEST_TIMEOUT = 30

SEASON_URL_RE = re.compile(r"se-k(\d{4})(\d{4})")

log = logging.getLogger("ingest")


class RoundNotFound(Exception):
    """Regulärer Abbruchgrund: Spieltag existiert nicht (Saisonende)."""


class FetchError(Exception):
    """Nicht behebbarer HTTP-Fehler (nach Retries oder bei 4xx != 404)."""


class PlausibilityBlocked(Exception):
    """Die Plausibilitätsprüfung (kicker_ingest_safety) hat einen Rückgang
    entdeckt, der nicht durch den bekannten Vorsaison-Spiegel-Umbruch
    erklärt ist. Ohne --force wird der Schreibvorgang zurückgerollt."""


# --------------------------------------------------------------------------
# HTTP-Schicht
# --------------------------------------------------------------------------

_last_request_at = 0.0


def _throttle() -> None:
    global _last_request_at
    elapsed = time.monotonic() - _last_request_at
    wait = MIN_REQUEST_INTERVAL - elapsed
    if wait > 0:
        time.sleep(wait)


def fetch(url: str) -> tuple[int, str]:
    """Holt eine URL mit Retry/Backoff. Gibt (status, text) zurück.

    Wirft RoundNotFound bei 404, FetchError bei anderen nicht behebbaren
    Fehlern (4xx außer 404, oder Erschöpfung der Retries bei 5xx/Timeout).
    """
    global _last_request_at
    last_exc: Exception | None = None
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if delay:
            log.warning("Retry in %ss nach Fehler: %s", delay, last_exc)
            time.sleep(delay)
        _throttle()
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=REQUEST_TIMEOUT,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_exc = exc
            _last_request_at = time.monotonic()
            continue
        finally:
            _last_request_at = time.monotonic()

        if resp.status_code == 404:
            raise RoundNotFound(url)
        if resp.status_code >= 500:
            last_exc = FetchError(f"HTTP {resp.status_code} für {url}")
            continue
        if resp.status_code >= 400:
            raise FetchError(f"HTTP {resp.status_code} für {url}: {resp.text[:200]}")
        return resp.status_code, resp.text

    raise FetchError(f"Erschöpfte Retries für {url}: {last_exc}")


# --------------------------------------------------------------------------
# Konfiguration
# --------------------------------------------------------------------------

@dataclass
class Source:
    liga: int
    saison: int
    url: str
    season_id: str


def load_sources(path: Path) -> list[Source]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    sources = []
    for entry in data.get("source", []):
        url = entry["url"]
        m = SEASON_URL_RE.search(url)
        if not m:
            raise ValueError(f"Konnte season_id nicht aus URL parsen: {url}")
        url_liga, url_jahr = int(m.group(1)), int(m.group(2))
        if url_liga != entry["liga"] or url_jahr != entry["saison"]:
            raise ValueError(
                f"kicker_sources.toml widerspricht sich: liga={entry['liga']} saison={entry['saison']} "
                f"aber URL sagt liga={url_liga} saison={url_jahr} ({url})"
            )
        season_id = f"se-k{url_liga:04d}{url_jahr:04d}"
        sources.append(Source(liga=entry["liga"], saison=entry["saison"], url=url, season_id=season_id))
    return sources


# --------------------------------------------------------------------------
# DB-Hilfsfunktionen
# --------------------------------------------------------------------------

def open_db(path: Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def store_raw_payload(conn: sqlite3.Connection, url: str, kind: str, text: str, fetched_at: str) -> bool:
    """Schreibt den Rohpayload. Gibt True zurück, wenn sich der Inhalt geändert hat."""
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    cur = conn.execute(
        """
        INSERT INTO raw_payload (url, kind, fetched_at, content_hash, payload)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (url, content_hash) DO NOTHING
        """,
        (url, kind, fetched_at, content_hash, text),
    )
    return cur.rowcount > 0


# --------------------------------------------------------------------------
# Saisondatei
# --------------------------------------------------------------------------

def ingest_season(conn: sqlite3.Connection, source: Source, dry_run: bool, force: bool = False) -> dict[str, Any]:
    t0 = time.monotonic()
    status, text = fetch(source.url)

    fetched_at = utcnow_iso()
    if dry_run:
        # Trotzdem parsen, um Fehler früh sichtbar zu machen, aber nichts schreiben.
        data = json.loads(text)
        counts = _season_counts(data)
        return {"status": status, "changed": None, "counts": counts, "elapsed": time.monotonic() - t0}

    conn.execute("BEGIN")
    try:
        data = json.loads(text)
        # Plausibilitätsprüfung VOR dem Schreiben, damit conn noch den
        # alten Stand sieht -- unterscheidet den erwarteten
        # Vorsaison->Live-Umbruch von einem kaputten/unvollständigen
        # Abruf (siehe kicker_ingest_safety.py).
        check = safety.check_season_plausibility(conn, source.season_id, source.liga, source.saison, data)
        check.log_all()
        if check.blocking and not force:
            conn.execute("ROLLBACK")
            raise PlausibilityBlocked(
                f"{source.season_id}: Plausibilitätsprüfung blockiert den Schreibvorgang "
                f"({len(check.warnings)} Warnung(en), siehe Log). Mit --force erneut versuchen, "
                f"wenn der Rückgang nach Prüfung erwartet ist."
            )
        changed = store_raw_payload(conn, source.url, "season", text, fetched_at)
        counts = _write_season(conn, source, data, fetched_at)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return {"status": status, "changed": changed, "counts": counts, "elapsed": time.monotonic() - t0}


def _season_counts(data: dict) -> dict[str, int]:
    return {
        "teams": len(data.get("teams", [])),
        "players": len(data.get("players", [])),
        "matches": len(data.get("matches", [])),
        "rounds": len(data.get("rounds", [])),
    }


def _write_season(conn: sqlite3.Connection, source: Source, data: dict, fetched_at: str) -> dict[str, int]:
    matchdays = len(data.get("rounds", []))
    conn.execute(
        """
        INSERT INTO season (season_id, liga, jahr, matchdays)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (season_id) DO UPDATE SET
            liga = excluded.liga,
            jahr = excluded.jahr,
            matchdays = excluded.matchdays
        """,
        (source.season_id, source.liga, source.saison, matchdays),
    )

    for team in data.get("teams", []):
        conn.execute(
            """
            INSERT INTO team (team_id, name)
            VALUES (?, ?)
            ON CONFLICT (team_id) DO UPDATE SET name = excluded.name
            """,
            (team["id"], team.get("name")),
        )

    for player in data.get("players", []):
        conn.execute(
            """
            INSERT INTO player (player_id, first_name, last_name, display_name, display_long_name, birthday, country_code)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (player_id) DO UPDATE SET
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                display_name = excluded.display_name,
                display_long_name = excluded.display_long_name,
                birthday = excluded.birthday,
                country_code = excluded.country_code
            """,
            (
                player["id"],
                player.get("firstName"),
                player.get("lastName"),
                player.get("displayName"),
                player.get("displayLongName"),
                player.get("birthday"),
                player.get("countryCode"),
            ),
        )

        rbd = player.get("ratingBreakDown") or {}
        active = player.get("active")
        conn.execute(
            """
            INSERT INTO player_season (
                player_id, season_id, team_id, position, market_value, shirt_number,
                height, weight, active,
                rating_sum, rating_grade, rating_goals, rating_cards, rating_assists,
                rating_starter, rating_mvp, rating_clean_sheet, rating_joker, average_grade,
                goals, assists, cards_yellow_red, cards_red, starter, mvp, clean_sheet, joker,
                rating_was_imported, source_fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (player_id, season_id) DO UPDATE SET
                team_id = excluded.team_id,
                position = excluded.position,
                market_value = excluded.market_value,
                shirt_number = excluded.shirt_number,
                height = excluded.height,
                weight = excluded.weight,
                active = excluded.active,
                rating_sum = excluded.rating_sum,
                rating_grade = excluded.rating_grade,
                rating_goals = excluded.rating_goals,
                rating_cards = excluded.rating_cards,
                rating_assists = excluded.rating_assists,
                rating_starter = excluded.rating_starter,
                rating_mvp = excluded.rating_mvp,
                rating_clean_sheet = excluded.rating_clean_sheet,
                rating_joker = excluded.rating_joker,
                average_grade = excluded.average_grade,
                goals = excluded.goals,
                assists = excluded.assists,
                cards_yellow_red = excluded.cards_yellow_red,
                cards_red = excluded.cards_red,
                starter = excluded.starter,
                mvp = excluded.mvp,
                clean_sheet = excluded.clean_sheet,
                joker = excluded.joker,
                rating_was_imported = excluded.rating_was_imported,
                source_fetched_at = excluded.source_fetched_at
            """,
            (
                player["id"], source.season_id, player.get("teamId"), player.get("position"),
                _normalize_market_value(player.get("marketValue")), player.get("shirtNumber"), player.get("height"),
                player.get("weight"), _bool_to_int(active),
                rbd.get("ratingSum"), rbd.get("ratingGrade"), rbd.get("ratingGoals"),
                rbd.get("ratingCards"), rbd.get("ratingAssists"), rbd.get("ratingStarter"),
                rbd.get("ratingMvp"), rbd.get("ratingCleanSheet"), rbd.get("ratingJoker"),
                rbd.get("averageGrade"), rbd.get("goals"), rbd.get("assists"),
                rbd.get("cardsYellowRed"), rbd.get("cardsRed"), rbd.get("starter"),
                rbd.get("mvp"), rbd.get("cleanSheet"), rbd.get("joker"),
                _bool_to_int(rbd.get("ratingWasImported")), fetched_at,
            ),
        )

    for match in data.get("matches", []):
        round_id = match["roundId"]
        matchday = int(round_id[-4:])
        kickoff_ms = match.get("date")
        kickoff_utc = _ms_to_iso(kickoff_ms)
        conn.execute(
            """
            INSERT INTO match (match_id, season_id, matchday, home_team_id, guest_team_id, kickoff_utc, kickoff_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (match_id) DO UPDATE SET
                season_id = excluded.season_id,
                matchday = excluded.matchday,
                home_team_id = excluded.home_team_id,
                guest_team_id = excluded.guest_team_id,
                kickoff_utc = excluded.kickoff_utc,
                kickoff_ms = excluded.kickoff_ms
            """,
            (match["id"], source.season_id, matchday, match.get("homeTeamId"),
             match.get("guestTeamId"), kickoff_utc, kickoff_ms),
        )

    return _season_counts(data) | {"player_season": len(data.get("players", []))}


MARKET_VALUE_SENTINEL = 999_000_000  # "kein Marktwert vergeben" -- siehe Falle unten


def _normalize_market_value(value: Any) -> int | None:
    """kicker liefert 999000000 als Sentinel für "kein Marktwert vergeben"
    statt null -- tritt ausschließlich bei Spielern mit leerem
    ratingBreakDown auf (kein Vorsaison-Datensatz). Als echten Wert
    übernommen würde das jede Preisregression verzerren (log(999 Mio.) hat
    enormen Hebel) -- deshalb auf None normalisiert."""
    if value == MARKET_VALUE_SENTINEL:
        return None
    return value


def _bool_to_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(bool(value))


def _ms_to_iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


# --------------------------------------------------------------------------
# Spieltagsdatei
# --------------------------------------------------------------------------

def round_url(season_id: str, matchday: int) -> str:
    m = SEASON_URL_RE.search(season_id)
    if not m:
        raise ValueError(f"Ungültige season_id: {season_id}")
    comp, year = m.group(1), m.group(2)
    return f"https://www.kicker-libero.de/api/gameloop/v1/state/round/rn-k{comp}{year}{matchday:04d}.json"


def matchday_fully_loaded(conn: sqlite3.Connection, season_id: str, matchday: int) -> bool:
    rows = conn.execute(
        "SELECT match_id, state, home_score FROM match WHERE season_id = ? AND matchday = ?",
        (season_id, matchday),
    ).fetchall()
    if not rows:
        return False
    for match_id, state, home_score in rows:
        if state != "FINISHED" or home_score is None:
            return False
        (count,) = conn.execute(
            "SELECT COUNT(*) FROM player_match WHERE match_id = ?", (match_id,)
        ).fetchone()
        if count == 0:
            return False
    return True


def ingest_round(conn: sqlite3.Connection, season_id: str, matchday: int, dry_run: bool) -> dict[str, Any]:
    url = round_url(season_id, matchday)
    t0 = time.monotonic()
    status, text = fetch(url)
    fetched_at = utcnow_iso()

    if dry_run:
        data = json.loads(text)
        counts = _round_counts(data)
        return {"status": status, "changed": None, "counts": counts, "elapsed": time.monotonic() - t0, "url": url}

    conn.execute("BEGIN")
    try:
        changed = store_raw_payload(conn, url, "round", text, fetched_at)
        data = json.loads(text)
        counts = _write_round(conn, season_id, matchday, data)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {"status": status, "changed": changed, "counts": counts, "elapsed": time.monotonic() - t0, "url": url}


def _round_counts(data: dict) -> dict[str, int]:
    matches = data.get("matches", [])
    return {
        "matches": len(matches),
        "player_match": sum(len(m.get("players", [])) for m in matches),
    }


def _write_round(conn: sqlite3.Connection, season_id: str, matchday: int, data: dict) -> dict[str, int]:
    n_matches = 0
    n_player_match = 0
    for match in data.get("matches", []):
        n_matches += 1
        state = match.get("state")
        finished = state == "FINISHED"
        home_score = match.get("homeScore") if finished else None
        guest_score = match.get("guestScore") if finished else None

        conn.execute(
            """
            INSERT INTO match (match_id, season_id, matchday, home_score, guest_score, state)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (match_id) DO UPDATE SET
                season_id = COALESCE(season_id, excluded.season_id),
                matchday = COALESCE(matchday, excluded.matchday),
                home_score = excluded.home_score,
                guest_score = excluded.guest_score,
                state = excluded.state
            """,
            (match["id"], season_id, matchday, home_score, guest_score, state),
        )

        for p in match.get("players", []):
            n_player_match += 1
            # Spieltagsdateien können Spieler referenzieren, die inzwischen aus dem
            # aktuellen Kader-Snapshot der Saisondatei verschwunden sind (Transfer
            # ins Ausland, Karriereende o. ä. — nur aktueller Stand, kein Archiv).
            # Ohne Stub-Zeile würde die FK auf player_match verletzt.
            conn.execute(
                "INSERT INTO player (player_id) VALUES (?) ON CONFLICT (player_id) DO NOTHING",
                (p["id"],),
            )
            pbd = p.get("pointsBreakDown") or {}
            grade = pbd.get("grade")
            if grade == 0:
                grade = None  # 0 = "keine Note" bei nicht eingesetzten BENCH-Spielern
            conn.execute(
                """
                INSERT INTO player_match (
                    player_id, match_id, status, points, grade, goals, assists,
                    pts_grade, pts_goals, pts_cards, pts_assists, pts_starter,
                    pts_mvp, pts_joker, pts_clean_sheet, missed_info
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (player_id, match_id) DO UPDATE SET
                    status = excluded.status,
                    points = excluded.points,
                    grade = excluded.grade,
                    goals = excluded.goals,
                    assists = excluded.assists,
                    pts_grade = excluded.pts_grade,
                    pts_goals = excluded.pts_goals,
                    pts_cards = excluded.pts_cards,
                    pts_assists = excluded.pts_assists,
                    pts_starter = excluded.pts_starter,
                    pts_mvp = excluded.pts_mvp,
                    pts_joker = excluded.pts_joker,
                    pts_clean_sheet = excluded.pts_clean_sheet,
                    missed_info = excluded.missed_info
                """,
                (
                    p["id"], match["id"], p.get("status"), p.get("points"), grade,
                    pbd.get("goals"), pbd.get("assists"), pbd.get("pointsGrade"),
                    pbd.get("pointsGoals"), pbd.get("pointsCards"), pbd.get("pointsAssists"),
                    pbd.get("pointsStarter"), pbd.get("pointsMvp"), pbd.get("pointsJoker"),
                    pbd.get("pointsCleanSheet"), p.get("missedInfo"),
                ),
            )

    return {"matches": n_matches, "player_match": n_player_match}


# --------------------------------------------------------------------------
# Orchestrierung
# --------------------------------------------------------------------------

def run(args: argparse.Namespace) -> int:
    sources = load_sources(Path(args.sources))
    if args.liga is not None:
        sources = [s for s in sources if s.liga == args.liga]
    if args.saison is not None:
        sources = [s for s in sources if s.saison == args.saison]
    if not sources:
        log.error("Keine passenden Einträge in kicker_sources.toml für die angegebenen Filter.")
        return 1

    conn = None
    if not args.dry_run:
        db_path = Path(args.db)
        if not args.no_backup:
            safety.backup_db(db_path, db_path.parent / "backups")
        conn = open_db(db_path)

    had_error = False
    for source in sources:
        matchdays = None
        if not args.skip_seasons:
            try:
                result = ingest_season(conn, source, args.dry_run, force=args.force)
                log.info(
                    "[season] %s %s changed=%s %s (%.1fs)",
                    result["status"], source.season_id,
                    _fmt_changed(result["changed"]),
                    " ".join(f"{k}={v}" for k, v in result["counts"].items()),
                    result["elapsed"],
                )
                matchdays = result["counts"].get("rounds") or result["counts"].get("matches")
            except FetchError as exc:
                log.error("[season] Fehler bei %s: %s", source.season_id, exc)
                had_error = True
                continue
            except PlausibilityBlocked as exc:
                log.error("[season] %s", exc)
                had_error = True
                continue

        if args.skip_rounds:
            continue

        if matchdays is None:
            if conn is None:
                log.warning(
                    "[round ] --dry-run + --skip-seasons: Spieltagszahl unbekannt für %s, überspringe Spieltage",
                    source.season_id,
                )
                continue
            row = conn.execute(
                "SELECT matchdays FROM season WHERE season_id = ?", (source.season_id,)
            ).fetchone()
            matchdays = row[0] if row else None
            if matchdays is None:
                log.warning(
                    "[round ] Spieltagszahl für %s unbekannt (Saisondatei nie geladen), überspringe",
                    source.season_id,
                )
                continue

        matchday_range = [args.matchday] if args.matchday is not None else range(1, matchdays + 1)
        for md in matchday_range:
            if not args.dry_run and not args.force_refetch and matchday_fully_loaded(conn, source.season_id, md):
                log.info("[round ] skip rn-...%04d (vollständig, --force-refetch überschreibt)", md)
                continue
            try:
                result = ingest_round(conn, source.season_id, md, args.dry_run)
                log.info(
                    "[round ] %s %s changed=%s %s (%.1fs)",
                    result["status"], result["url"].rsplit("/", 1)[-1],
                    _fmt_changed(result["changed"]),
                    " ".join(f"{k}={v}" for k, v in result["counts"].items()),
                    result["elapsed"],
                )
            except RoundNotFound:
                log.info("[round ] 404 %s Spieltag %d — Saisonende erreicht, weiter", source.season_id, md)
                break
            except FetchError as exc:
                log.error("[round ] Fehler bei %s Spieltag %d: %s", source.season_id, md, exc)
                had_error = True
                continue

    if conn is not None:
        conn.close()
    return 1 if had_error else 0


def _fmt_changed(changed: bool | None) -> str:
    if changed is None:
        return "n/a"
    return "yes" if changed else "no"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liga", type=int, help="Nur diese Liga (1|2|3)")
    parser.add_argument("--saison", type=int, help="Nur diese Saison (Startjahr, z. B. 2025)")
    parser.add_argument("--matchday", type=int, help="Nur diesen Spieltag")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help="Pfad zur SQLite-Datenbank")
    parser.add_argument("--sources", default=DEFAULT_SOURCES_TOML, help="Pfad zur Quellkonfiguration")
    parser.add_argument("--force-refetch", action="store_true", help="Bereits vollständige Spieltage erneut laden")
    parser.add_argument(
        "--force", action="store_true",
        help="Plausibilitätswarnungen (kicker_ingest_safety) ignorieren und trotzdem committen",
    )
    parser.add_argument("--no-backup", action="store_true", help="Backup vor dem Schreiben überspringen")
    parser.add_argument("--dry-run", action="store_true", help="Holen und parsen, aber nichts in die DB schreiben")
    parser.add_argument("--skip-seasons", action="store_true", help="Keine Saisondateien laden")
    parser.add_argument("--skip-rounds", action="store_true", help="Keine Spieltagsdateien laden")
    parser.add_argument("--verbose", action="store_true", help="Retry-/Backoff-Details mitloggen")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
        stream=sys.stdout,
    )
    if not args.verbose:
        logging.getLogger("urllib3").setLevel(logging.WARNING)

    return run(args)


if __name__ == "__main__":
    sys.exit(main())
