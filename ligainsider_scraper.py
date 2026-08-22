#!/usr/bin/env python3
"""LigaInsider-Sammeln (Stufe 1 der 4-Stufen-Pipeline, PROJECT_CONTEXT.md 5.1).

Holt die Verletzten-/Gesperrten-Übersicht je Liga (eine URL, alle Vereine
gruppiert, serverseitig gerendert). robots.txt erlaubt alles (von
kicker-manager geprüft, `Disallow:` leer -- diese Prüfung gilt weiterhin,
dieselbe Quelle). Sammelt nur -- Rohpayload mit Abrufzeitpunkt, keine
Extraktion, kein Schreiben in annotation. Struktur (Spieler-/Vereinslinks
mit IDs, Status im Icon-Dateinamen, <h2>-Gruppierung je Verein) 1:1 aus
kicker-manager übernommen, dort gegen die echte Seite verifiziert.

Rohpayload landet in ligainsider.db (Tabelle raw_payload), nicht in
kicker.db -- kicker.db ist read-only angehängt (siehe db.py). kicker/
understat bleiben Sache der externen Ingest-Pipeline bzw. der eigenen
Mirror-/Ingest-Skripte (understat_mirror.py/understat_ingest.py).
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import time
from datetime import datetime, timezone

import requests

import db

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
MIN_REQUEST_INTERVAL = 2.0  # höflicher als bei kicker selbst -- kleinere Seite, weniger Last nötig
REQUEST_TIMEOUT = 30

URLS = {
    1: "https://www.ligainsider.de/bundesliga/verletzte-und-gesperrte-spieler/",
    2: "https://www.ligainsider.de/2-bundesliga/verletzte-und-gesperrte-spieler/",
    3: "https://www.ligainsider.de/3-liga/verletzte-und-gesperrte-spieler/",
}

log = logging.getLogger("ligainsider.scraper")

_last_request_at = 0.0


def _throttle() -> None:
    global _last_request_at
    wait = MIN_REQUEST_INTERVAL - (time.monotonic() - _last_request_at)
    if wait > 0:
        time.sleep(wait)


def fetch(url: str) -> str:
    global _last_request_at
    _throttle()
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
    _last_request_at = time.monotonic()
    resp.raise_for_status()
    return resp.text


def store_raw(conn, url: str, html: str, fetched_at: str, kind: str = "ligainsider") -> bool:
    """kind='ligainsider' für die Verletzten-/Gesperrten-Seite (Default),
    kind='ligainsider_ranking' für die Ranking-Seiten (ligainsider_ranking_scraper.py)
    -- dieselbe Tabelle, wiederverwendet statt dupliziert."""
    content_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()
    cur = conn.execute(
        """
        INSERT INTO ligainsider.raw_payload (url, kind, fetched_at, content_hash, payload)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (url, content_hash) DO NOTHING
        """,
        (url, kind, fetched_at, content_hash, html),
    )
    return cur.rowcount > 0


def collect(liga: int) -> tuple[bool, str]:
    url = URLS[liga]
    html = fetch(url)
    conn = db.get_connection()
    fetched_at = datetime.now(timezone.utc).isoformat()
    conn.execute("BEGIN")
    try:
        changed = store_raw(conn, url, html, fetched_at)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.close()
    return changed, html


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liga", type=int, choices=(1, 2, 3), action="append",
                         help="Nur diese Liga(en); ohne Angabe alle drei")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s", stream=sys.stdout)

    ligen = args.liga or [1, 2, 3]
    for liga in ligen:
        changed, html = collect(liga)
        log.info("[ligainsider] Liga %d: %d Bytes, changed=%s", liga, len(html), changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
