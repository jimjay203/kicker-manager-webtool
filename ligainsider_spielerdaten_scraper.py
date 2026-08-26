#!/usr/bin/env python3
"""LigaInsider-Spielerdaten je Spieltag sammeln (Ergänzung zur Ranking- und
Verletzten-Pipeline, PROJECT_CONTEXT.md 5.1).

Warum zusätzlich zum Ranking-Scraper: `ligainsider_ranking_scraper.py` holt
dieselben Kennzahlen nur als SAISON-Aggregat je Kategorie. Für die
Note-Bias-Analyse (PROJECT_CONTEXT.md 9.5) war genau das die begrenzende
Stelle -- die offensiven Prozessdaten (understat) liegen pro Spiel vor, die
defensiven nur pro Saison, weshalb sich beides bisher nur auf der gröberen
Saisonebene zusammenführen ließ. Gemessene Folge: die Trennung zwischen
"kicker bevorzugt diese Rolle wirklich" und "meine Merkmale sehen ihre
Arbeit nicht" musste auf 700 Spieler-Saisons statt auf zehntausenden
Einzelspielen geschätzt werden.

Die Spielerdatenseite
`/<name>_<liga-insider-id>/bundesliga_daten/saison-<von>-<bis>/` enthält
dieselben 16 Kennzahlen **je Spieltag**, dazu die in diesem Spiel
tatsächlich eingenommene Position (z. B. 'IV') bzw. 'B' für Bank.

Sammelt nur -- Rohpayload mit Abrufzeitpunkt, keine Extraktion (die macht
`ligainsider_spielerdaten_ingest.py`), wie bei den beiden anderen
LigaInsider-Pipelines. Die Spieler-IDs kommen aus `ligainsider.xref_player`
(`externe_id`), es wird also nichts geraten -- wer dort nicht verknüpft ist,
wird auch nicht abgerufen.

    # Machbarkeitslauf: nur die Spieler eines gespeicherten Kaderlaufs
    python3 ligainsider_spielerdaten_scraper.py --kader-lauf 1 --saison-ab 2025
    # alle verknüpften Liga-1-Spieler der Saison
    python3 ligainsider_spielerdaten_scraper.py --alle --saison-ab 2025
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import db
from ligainsider_scraper import fetch, store_raw

log = logging.getLogger("ligainsider.spielerdaten_scraper")

# Voreingestellte Logdatei im Projektverzeichnis -- ein Lauf über alle
# verknüpften Spieler dauert je Saison rund 18 Minuten (2 Sekunden Drosselung
# je Abruf), da will man den Fortschritt mitlesen können, ohne den Prozess im
# Vordergrund zu halten:  tail -f ligainsider_spielerdaten.log
STANDARD_LOG = Path(__file__).parent / "ligainsider_spielerdaten.log"

LIGA_PFAD = {1: "bundesliga", 2: "2-bundesliga", 3: "3-liga"}
KIND = "ligainsider_spielerdaten"


def spieler_url(name_slug: str, extern_id: str, liga: int, saison_von: int) -> str:
    return (
        f"https://www.ligainsider.de/{name_slug}_{extern_id}/"
        f"{LIGA_PFAD[liga]}_daten/saison-{saison_von}-{saison_von + 1}/"
    )


def name_slug(name: str) -> str:
    """LigaInsider-URL-Slug aus dem Anzeigenamen. Der Slug ist Teil der URL,
    aber nicht Teil der Identität -- LigaInsider leitet auf die kanonische
    Form um, wenn er nicht exakt stimmt (an Umlautnamen geprüft). Deshalb
    reicht eine einfache Normalisierung; die ID hinter dem Unterstrich ist
    das, was tatsächlich auflöst."""
    s = name.lower().strip()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"),
                 ("á", "a"), ("à", "a"), ("â", "a"), ("ã", "a"), ("å", "a"),
                 ("é", "e"), ("è", "e"), ("ê", "e"), ("í", "i"), ("ì", "i"),
                 ("ó", "o"), ("ò", "o"), ("ô", "o"), ("õ", "o"),
                 ("ú", "u"), ("ù", "u"), ("û", "u"), ("ç", "c"), ("ñ", "n"),
                 ("ø", "o"), ("š", "s"), ("ć", "c"), ("č", "c"), ("ž", "z")):
        s = s.replace(a, b)
    return "-".join("".join(ch for ch in teil if ch.isalnum()) for teil in s.split() if teil)


def zielspieler(conn, kader_lauf: int | None, alle: bool, season_id: str) -> list[tuple[str, str]]:
    """(externe_id, name) der abzurufenden Spieler -- entweder die eines
    gespeicherten Kaderlaufs (kleiner Machbarkeitslauf) oder alle über
    xref_player verknüpften Spieler der Zielsaison."""
    if kader_lauf is not None:
        sql = """
            SELECT DISTINCT xp.externe_id,
                   COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name) AS name
            FROM kader_lauf_spieler kls
            JOIN ligainsider.xref_player xp
              ON xp.player_id = kls.player_id AND xp.quelle = 'ligainsider'
            JOIN kicker.player p ON p.player_id = kls.player_id
            WHERE kls.kader_lauf_id = ?
        """
        rows = conn.execute(sql, (kader_lauf,)).fetchall()
    elif alle:
        sql = """
            SELECT DISTINCT xp.externe_id,
                   COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name) AS name
            FROM kicker.player_season ps
            JOIN ligainsider.xref_player xp
              ON xp.player_id = ps.player_id AND xp.quelle = 'ligainsider'
            JOIN kicker.player p ON p.player_id = ps.player_id
            WHERE ps.season_id = ?
        """
        rows = conn.execute(sql, (season_id,)).fetchall()
    else:
        return []
    return [(r[0], r[1]) for r in rows if r[0]]


def collect(extern_id: str, name: str, liga: int, saison_von: int) -> tuple[bool, str]:
    url = spieler_url(name_slug(name), extern_id, liga, saison_von)
    html = fetch(url)
    conn = db.get_connection()
    fetched_at = datetime.now(timezone.utc).isoformat()
    conn.execute("BEGIN")
    try:
        changed = store_raw(conn, url, html, fetched_at, kind=KIND)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return changed, url


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liga", type=int, default=1)
    parser.add_argument("--saison-ab", type=int, default=2025)
    parser.add_argument("--saison-bis", type=int)
    parser.add_argument("--kader-lauf", type=int, help="Nur die Spieler dieses kader_lauf (Machbarkeitslauf)")
    parser.add_argument("--alle", action="store_true", help="Alle über xref_player verknüpften Spieler der Saison")
    parser.add_argument("--season-id", default="se-k00012026")
    parser.add_argument("--limit", type=int, help="Nur die ersten N Spieler (Test)")
    parser.add_argument("--log", default=str(STANDARD_LOG),
                        help=f"Logdatei für den Fortschritt (Vorgabe: {STANDARD_LOG.name})")
    args = parser.parse_args()

    # Sowohl auf die Konsole als auch in die Datei -- die Datei wird nach
    # jeder Zeile geleert (flush), damit `tail -f` den Fortschritt live zeigt
    # und nicht erst am Ende blockweise.
    handler = logging.FileHandler(args.log, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%H:%M:%S"))
    logging.basicConfig(level=logging.INFO, format="%(message)s",
                        handlers=[logging.StreamHandler(), handler])

    conn = db.get_connection()
    spieler = zielspieler(conn, args.kader_lauf, args.alle, args.season_id)
    conn.close()
    if not spieler:
        log.error("Keine Zielspieler -- --kader-lauf oder --alle angeben.")
        return 2
    if args.limit:
        spieler = spieler[: args.limit]

    bis = args.saison_bis or args.saison_ab
    neu = fehler = erledigt = 0
    n_saisons = bis - args.saison_ab + 1
    gesamt = len(spieler) * n_saisons
    start = time.monotonic()
    log.info(f"{len(spieler)} Spieler x {n_saisons} Saison(s) = {gesamt} Abrufe "
             f"(~{gesamt * 2 // 60} min bei 2s Drosselung)")
    log.info(f"Fortschritt mitlesen:  tail -f {args.log}\n")

    for i, (extern_id, name) in enumerate(spieler, 1):
        for saison in range(args.saison_ab, bis + 1):
            try:
                changed, _url = collect(extern_id, name, args.liga, saison)
                neu += int(changed)
                status = "neu" if changed else "unverändert"
            except Exception as exc:
                fehler += 1
                status = f"FEHLER: {exc}"
            erledigt += 1

            anteil = erledigt / gesamt
            # Restzeit aus der tatsächlich gemessenen Rate, nicht aus der
            # Drosselung geschätzt -- Netzlatenz und Fehler verschieben das
            # sonst spürbar.
            verstrichen = time.monotonic() - start
            rest_s = int(verstrichen / erledigt * (gesamt - erledigt)) if erledigt else 0
            balken = "#" * int(anteil * 28) + "." * (28 - int(anteil * 28))
            log.info(f"[{balken}] {anteil * 100:5.1f}%  {erledigt}/{gesamt}  "
                     f"Rest ~{rest_s // 60:2d}min  | {name[:26]:28s} {saison} {status}")

    dauer = int(time.monotonic() - start)
    log.info(f"\nFertig nach {dauer // 60} min {dauer % 60} s: "
             f"{neu} neue Payloads, {fehler} Fehler, {gesamt} Abrufe.")
    return 1 if fehler and not neu else 0


if __name__ == "__main__":
    sys.exit(main())
