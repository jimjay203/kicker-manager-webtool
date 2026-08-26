#!/usr/bin/env python3
"""LigaInsider-Ranking-Sammeln (Ergänzung zur Verletzten-/Gesperrten-Pipeline,
PROJECT_CONTEXT.md 5.1). Holt die saisonalen Ranking-Seiten
(`/bundesliga/ranking-top-10/<kategorie>/saison-<von>-<bis>/`) -- trotz
"top-10" im URL-Pfad enthält die Tabelle alle Spieler der Liga mit
mindestens einer Aktion in der Kategorie (verifiziert: Tacklingquote 2024/25
= 243 Zeilen). robots.txt erlaubt alles (`Disallow:` leer, gilt für den
ganzen Host, siehe ligainsider_scraper.py-Docstring).

Sammelt nur -- Rohpayload mit Abrufzeitpunkt, keine Extraktion (die macht
ligainsider_ranking_ingest.py). Rohpayload landet in ligainsider.db
(raw_payload, kind='ligainsider_ranking'), analog zur bestehenden
Verletzten-Pipeline.

    python3 ligainsider_ranking_scraper.py                        # alle 22 Kategorien, Liga 1, ab 2020
    python3 ligainsider_ranking_scraper.py --kategorie tacklingquote --saison-ab 2024
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone

import db
from ligainsider_scraper import fetch, store_raw

log = logging.getLogger("ligainsider.ranking_scraper")

# Alle 22 Kategorien der Ranking-Übersicht (verifiziert gegen die echte
# Seite, Stand August 2026 -- Liste der verlinkten Kategorien auf jeder
# Ranking-Seite selbst).
KATEGORIEN = [
    "passquote", "zweikampfquote", "luftkampfquote", "tacklingquote", "fouls",
    "geklaerte-baelle", "abgefangene-baelle", "balleroberungen", "ballverluste",
    "erfolgreiche-dribblings", "torschussvorlagen", "grosschancen-kreiert",
    "torschuesse", "schussgenauigkeit", "error", "geblockte-baelle",
    "abgewehrte-schuesse", "paraden", "weisse-weste", "strafraumbeherrschung",
    "abgewehrte-elfmeter", "grosschancen-pariert",
]

LIGA_PFAD = {1: "bundesliga", 2: "2-bundesliga", 3: "3-liga"}


def ranking_url(liga: int, kategorie: str, saison_von: int) -> str:
    return (
        f"https://www.ligainsider.de/{LIGA_PFAD[liga]}/ranking-top-10/"
        f"{kategorie}/saison-{saison_von}-{saison_von + 1}/"
    )


def collect(liga: int, kategorie: str, saison_von: int) -> tuple[bool, int]:
    url = ranking_url(liga, kategorie, saison_von)
    html = fetch(url)
    conn = db.get_connection()
    fetched_at = datetime.now(timezone.utc).isoformat()
    conn.execute("BEGIN")
    try:
        changed = store_raw(conn, url, html, fetched_at, kind="ligainsider_ranking")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.close()
    return changed, len(html)


def run(liga: int = 1, kategorien: list[str] | None = None, saison_ab: int = 2020, saison_bis: int = 2026) -> int:
    kategorien = kategorien or KATEGORIEN
    saisons = list(range(saison_ab, saison_bis + 1))
    log.info(
        "[ranking] Liga %d, %d Kategorien x %d Saisons = %d Abrufe",
        liga, len(kategorien), len(saisons), len(kategorien) * len(saisons),
    )

    n_changed = 0
    for kategorie in kategorien:
        for saison_von in saisons:
            changed, n_bytes = collect(liga, kategorie, saison_von)
            n_changed += changed
            log.info(
                "  %-24s %d-%d: %6d Bytes%s",
                kategorie, saison_von, saison_von + 1, n_bytes, " (neu)" if changed else "",
            )
    log.info("[ranking] Fertig: %d von %d Seiten neu/geändert", n_changed, len(kategorien) * len(saisons))
    return n_changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liga", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--kategorie", action="append", choices=KATEGORIEN,
                         help="Nur diese Kategorie(n); ohne Angabe alle 22")
    parser.add_argument("--saison-ab", type=int, default=2020,
                         help="Erste Saison (Startjahr), Default 2020 -- deckt das understat/kicker-Fenster ab")
    parser.add_argument("--saison-bis", type=int, default=2026,
                         help="Letzte Saison (Startjahr), Default 2026 (2026/27, vor Saisonstart leer)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s", stream=sys.stdout)

    run(args.liga, args.kategorie, args.saison_ab, args.saison_bis)
    return 0


if __name__ == "__main__":
    sys.exit(main())
