#!/usr/bin/env python3
"""LigaInsider-Ranking-Ingest -- parst die zuletzt gesammelten Ranking-
Rohpayloads (raw_payload, kind='ligainsider_ranking', siehe
ligainsider_ranking_scraper.py) und legt sie strukturiert in `ranking` ab
(schema_ligainsider.sql).

Anders als die Verletzten-/Gesperrten-Pipeline (5.1) kein vierstufiger
Sammeln/Extrahieren/Vorschlagen/Bestätigen-Umweg: die Spieler-ID ist
stabil und numerisch (derselbe Linkmuster-ID-Typ wie bei der Verletzten-
Pipeline, `PLAYER_LINK_RE`), keine Namens-Fuzzy-Zuordnung mit
Bestätigungsschritt nötig. Ein einmal über die Verletzten-Pipeline
bestätigter Spieler (xref_player, quelle='ligainsider') matcht sein
Ranking automatisch über dieselbe externe_id -- die Verknüpfung passiert
zur Lesezeit über einen Join, nicht redundant hier gespeichert.

Tabellenstruktur variiert je Kategorie (1-3 kategoriespezifische
Metrik-Spalten nach Einsätze/Spielminuten, siehe schema_ligainsider.sql-
Kommentar) -- deshalb eine Zeile je Metrik-Spalte (EAV), nicht eine feste
Spaltenliste je Kategorie.

    python3 ligainsider_ranking_ingest.py                # alle gesammelten Payloads
    python3 ligainsider_ranking_ingest.py --kategorie tacklingquote
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
import unicodedata

from bs4 import BeautifulSoup

import db
from ligainsider_extract import PLAYER_LINK_RE

log = logging.getLogger("ligainsider.ranking_ingest")

# Feste Kernspalten vor den kategoriespezifischen Metrik-Spalten (siehe
# Vorprüfung: Index 0 Foto/CSS-Klasse, 1 Rang -- leer, Zeilenposition zählt
# --, 2 Spieler, 3 Verein, 4 Position, 5 Einsätze, 6 Spielminuten).
N_KERNSPALTEN = 7


def slugify(text: str) -> str:
    """'Erfolgreiche Tacklings' -> 'erfolgreiche_tacklings', 'Weiße Weste' ->
    'weisse_weste'. ß decodiert unter NFKD nicht (eigener Codepoint, keine
    Diakritika-Kombination) -- deshalb vorab explizit zu 'ss', danach
    Umlaute/Diakritika per NFKD entfernen, Rest zu '_'."""
    text = text.replace("ß", "ss")
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(c for c in nfkd if not unicodedata.combining(c))
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_text).strip("_").lower()
    return slug or "wert"


def _parse_number(text: str) -> float | None:
    """'73,9%' -> 73.9, '1.389' -> 1389, '' -> None -- deutsches Zahlenformat
    (Punkt als Tausendertrennzeichen, Komma als Dezimaltrennzeichen)."""
    text = text.strip().replace("%", "").replace(".", "").replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_ranking(html: str, kategorie: str, liga: int, saison: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table", class_="ranking_table")
    if table is None:
        return []

    # get_text(strip=True) OHNE separator klebt Text aus verschachtelten
    # <span>/<a>-Kindknoten ohne Leerzeichen zusammen (bs4-Falle: jeder
    # Textknoten wird einzeln gestrippt und dann mit separator="" (Default)
    # verbunden) -- deshalb überall get_text(" ", strip=True).
    header_cells = table.find("tr").find_all(["th", "td"])
    metrik_namen = [slugify(c.get_text(" ", strip=True)) for c in header_cells[N_KERNSPALTEN:]]

    rows: list[dict] = []
    data_rows = [tr for tr in table.find_all("tr") if tr.find("td")]
    for rang, tr in enumerate(data_rows, start=1):
        cells = tr.find_all("td")
        if len(cells) < N_KERNSPALTEN:
            continue
        player_link = cells[2].find("a", href=True)
        player_m = PLAYER_LINK_RE.match(player_link["href"]) if player_link else None
        if player_m is None:
            continue  # keine auswertbare Spieler-ID, Zeile überspringen

        basis = {
            "kategorie": kategorie, "liga": liga, "saison": saison, "rang": rang,
            "player_extern": player_m.group(2),
            "spieler_name": cells[2].get_text(" ", strip=True),
            # Vereinsname (Klartext), nicht die numerische Vereins-ID aus dem
            # Link -- konsistent mit meldung.team_extern (ligainsider_extract.py),
            # das ebenfalls den Klartextnamen hält, nicht eine ID.
            "team_extern": cells[3].get_text(" ", strip=True) or None,
            "position": cells[4].get_text(" ", strip=True),
            "einsaetze": _parse_number(cells[5].get_text(" ", strip=True)),
            "spielminuten": _parse_number(cells[6].get_text(" ", strip=True)),
        }
        for i, name in enumerate(metrik_namen):
            wert = _parse_number(cells[N_KERNSPALTEN + i].get_text(" ", strip=True)) if N_KERNSPALTEN + i < len(cells) else None
            rows.append({**basis, "metrik_spalte": name, "metrik_wert": wert})
    return rows


def store_ranking(conn, kategorie: str, liga: int, saison: str, rows: list[dict]) -> int:
    conn.execute(
        "DELETE FROM ligainsider.ranking WHERE kategorie = ? AND liga = ? AND saison = ?",
        (kategorie, liga, saison),
    )
    if rows:
        conn.executemany(
            """
            INSERT INTO ligainsider.ranking
                (kategorie, liga, saison, rang, player_extern, spieler_name, team_extern,
                 position, einsaetze, spielminuten, metrik_spalte, metrik_wert)
            VALUES (:kategorie, :liga, :saison, :rang, :player_extern, :spieler_name, :team_extern,
                    :position, :einsaetze, :spielminuten, :metrik_spalte, :metrik_wert)
            """,
            rows,
        )
    return len({(r["kategorie"], r["liga"], r["saison"], r["player_extern"]) for r in rows})


def _latest_payloads(conn, kategorie_filter: list[str] | None) -> list[tuple[str, str]]:
    """Neueste Payload je URL (kind='ligainsider_ranking') -- eine URL pro
    (Kategorie, Saison), also implizit auch neueste je Kategorie/Saison."""
    rows = conn.execute(
        """
        SELECT url, payload, MAX(id) FROM ligainsider.raw_payload
        WHERE kind = 'ligainsider_ranking'
        GROUP BY url
        """
    ).fetchall()
    result = []
    for url, payload, _ in rows:
        if kategorie_filter and not any(f"/{k}/" in url for k in kategorie_filter):
            continue
        result.append((url, payload))
    return result


URL_RE = re.compile(r"/(bundesliga|2-bundesliga|3-liga)/ranking-top-10/([a-z0-9-]+)/saison-(\d{4})-(\d{4})/?$")
LIGA_FROM_PFAD = {"bundesliga": 1, "2-bundesliga": 2, "3-liga": 3}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kategorie", action="append", help="Nur diese Kategorie(n); ohne Angabe alle gesammelten")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s", stream=sys.stdout)

    conn = db.get_connection()
    payloads = _latest_payloads(conn, args.kategorie)
    if not payloads:
        log.warning("Keine Ranking-Rohpayloads vorhanden -- erst ligainsider_ranking_scraper.py laufen lassen")
        conn.close()
        return 1

    n_seiten = n_zeilen = 0
    for url, html in payloads:
        m = URL_RE.search(url)
        if not m:
            log.warning("URL passt nicht ins erwartete Muster, übersprungen: %s", url)
            continue
        liga = LIGA_FROM_PFAD[m.group(1)]
        kategorie = m.group(2)
        saison = f"{m.group(3)}-{m.group(4)}"
        rows = parse_ranking(html, kategorie, liga, saison)
        n_spieler = store_ranking(conn, kategorie, liga, saison, rows)
        n_seiten += 1
        n_zeilen += len(rows)
        log.info("  %-24s %s: %d Spieler", kategorie, saison, n_spieler)
    conn.commit()
    conn.close()
    log.info("Fertig: %d Seiten verarbeitet, %d Metrik-Zeilen gesamt", n_seiten, n_zeilen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
