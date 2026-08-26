#!/usr/bin/env python3
"""LigaInsider-Extrahieren + Vorschlagen (Stufen 2+3 der 4-Stufen-Pipeline,
PROJECT_CONTEXT.md 5.1).

Liest den zuletzt gesammelten Rohpayload (raw_payload, kind='ligainsider',
planner.db) je Liga, parst die Zeilen (BeautifulSoup, Struktur siehe
ligainsider_scraper.py-Docstring) und legt sie als `meldung` ab --
verarbeitet=0, noch keine Zuordnung zu einer kicker-Spieler-ID.

Weder Scraper noch dieses Skript schreiben je direkt in annotation. Die
Zuordnung zu `pl-k...` läuft über xref_player (quelle='ligainsider'),
einmalig über die in den Links steckende LigaInsider-ID -- danach stabil,
auch bei Umlautschreibweisen und Vereinswechsel. Ohne vorhandenes xref bleibt
eine Meldung mit player_extern (der LigaInsider-ID) unverarbeitet liegen,
bis sie über ligainsider_confirm.py einem pl-k... zugeordnet wird.
"""
from __future__ import annotations

import argparse
import logging
import re
import sqlite3
import sys
from datetime import datetime, timezone

from bs4 import BeautifulSoup

import db

log = logging.getLogger("ligainsider.extract")

STATUS_FROM_ICON = {
    "verletzung.png": "verletzung",
    "aufbautraining.png": "aufbautraining",
    "gelb-rote-karte.png": "gelb_rote_karte",
    "verbannung.png": "sperre",
}
PLAYER_LINK_RE = re.compile(r"^/([a-z0-9-]+)_(\d+)/?$")


def latest_payload(conn: sqlite3.Connection, url: str) -> tuple[str, str] | None:
    row = conn.execute(
        "SELECT payload, fetched_at FROM ligainsider.raw_payload WHERE url = ? AND kind = 'ligainsider' ORDER BY id DESC LIMIT 1",
        (url,),
    ).fetchone()
    return (row[0], row[1]) if row else None


def parse_rows(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    rows = []
    current_team_heading = None
    for el in soup.find_all(["h2", "div"]):
        if el.name == "h2":
            current_team_heading = el.get_text(strip=True)
            continue
        if el.name == "div" and "small_table_row" in (el.get("class") or []):
            link = el.select_one(".left_title a") or el.find("a")
            if link is None:
                link = el.find_previous("a")
            href = link["href"] if link and link.has_attr("href") else None
            name_el = el.select_one(".left_title strong")
            icon_el = el.select_one(".left_icon img")
            grund_el = el.select_one(".small_table_column2 span")
            seit_el = el.select_one(".small_table_column4 span")

            player_slug_id = None
            if href:
                m = PLAYER_LINK_RE.match(href)
                if m:
                    player_slug_id = m.group(2)

            icon_src = icon_el["src"] if icon_el and icon_el.has_attr("src") else ""
            icon_file = icon_src.rsplit("/", 1)[-1] if icon_src else ""
            status = STATUS_FROM_ICON.get(icon_file, icon_file or "unbekannt")

            rows.append({
                "team_extern": current_team_heading,
                "player_extern": player_slug_id,
                "player_name": name_el.get_text(strip=True) if name_el else None,
                "status_code": status,
                "grund": grund_el.get_text(strip=True) if grund_el else None,
                "fehlt_seit_roh": seit_el.get_text(strip=True) if seit_el else None,
            })
    return rows


def store_meldungen(conn: sqlite3.Connection, rows: list[dict], abgerufen_am: str) -> int:
    n = 0
    for r in rows:
        if not r["player_extern"]:
            continue
        # Ein Ereignis ist neu, wenn (player_extern, status_code, grund) sich
        # seit der letzten Meldung dieses Spielers geändert hat -- sonst
        # dieselbe fortlaufende Verletzung/Sperre, kein neues Ereignis.
        last = conn.execute(
            """
            SELECT status_code, grund FROM ligainsider.meldung
            WHERE player_extern = ? AND quelle = 'ligainsider'
            ORDER BY id DESC LIMIT 1
            """,
            (r["player_extern"],),
        ).fetchone()
        if last is not None and last[0] == r["status_code"] and last[1] == r["grund"]:
            continue
        conn.execute(
            """
            INSERT INTO ligainsider.meldung
                (quelle, externe_id, veroeffentlicht, abgerufen_am, player_extern, spieler_name,
                 team_extern, status_code, grund, rohtext, verarbeitet)
            VALUES ('ligainsider', ?, NULL, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                r["player_extern"], abgerufen_am, r["player_extern"], r["player_name"], r["team_extern"],
                r["status_code"], r["grund"], r["fehlt_seit_roh"],
            ),
        )
        n += 1
    return n


def run(ligen: list[int] | None = None) -> None:
    from ligainsider_scraper import URLS

    conn = db.get_connection()
    try:
        for liga in (ligen or [1]):
            payload = latest_payload(conn, URLS[liga])
            if payload is None:
                log.warning("[extract] Liga %d: kein Rohpayload vorhanden, erst ligainsider_scraper.py laufen lassen", liga)
                continue
            html, fetched_at = payload
            rows = parse_rows(html)
            neu = store_meldungen(conn, rows, datetime.now(timezone.utc).isoformat())
            conn.commit()
            log.info("[extract] Liga %d: %d Zeilen geparst, %d neue Meldungen", liga, len(rows), neu)
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liga", type=int, choices=(1,), action="append")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s", stream=sys.stdout)

    run(args.liga)
    return 0


if __name__ == "__main__":
    sys.exit(main())
