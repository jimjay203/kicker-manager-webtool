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

`--match` (bzw. automatisch am Ende von main()) verknüpft Ranking-Spieler
ohne bestehendes xref_player über denselben Namens-/Vereinsabgleich wie
ligainsider_confirm.suggest_matches() -- aber OHNE Bestätigen-Stufe: es
gibt für Rankings keine Meldungen-Prüfliste, die Zuordnung bleibt also
automatisch und ungeprüft (methode='name+verein_auto', zur Abgrenzung von
'manuell'). Tauglich für eine Analyse/Kaufkandidatenliste
(analysis_note_bias.py), nicht für automatisierte Kaderentscheidungen.
Überschreibt nie ein bestehendes xref_player (auch nicht ein bereits über
die Verletzten-Pipeline manuell bestätigtes) -- reine Ergänzung fehlender
Zuordnungen.

    python3 ligainsider_ranking_ingest.py                # alle gesammelten Payloads
    python3 ligainsider_ranking_ingest.py --kategorie tacklingquote
    python3 ligainsider_ranking_ingest.py --match         # nur Matching, kein Neu-Parsen
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
import unicodedata

import pandas as pd
from bs4 import BeautifulSoup

import db
from ligainsider_confirm import normalize_name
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


def match_ranking_players(conn) -> int:
    """Siehe Moduldocstring. WICHTIG: ranking.saison '2024-2025' entspricht
    kicker season.jahr=2024, NICHT 2025 -- die erste Ziffernfolge ist das
    Startjahr der Saison, genau wie bei understat_match.season (verifiziert:
    understat season=2024 hat Kickoffs ab August 2024). Eine falsche
    Zuordnung liefert hier spürbar schlechtere Matchraten, nicht nur einen
    Totalausfall -- deshalb beim Testen zusätzlich das Ergebnis prüfen, nicht
    nur "läuft ohne Fehler"."""
    unmatched = pd.read_sql_query(
        """
        SELECT DISTINCT r.saison, r.player_extern, r.spieler_name, r.team_extern
        FROM ligainsider.ranking r
        WHERE NOT EXISTS (
            SELECT 1 FROM ligainsider.xref_player xp
            WHERE xp.quelle = 'ligainsider' AND xp.externe_id = r.player_extern
        )
        """,
        conn,
    )
    if unmatched.empty:
        return 0

    matches: list[tuple[str, str, int]] = []
    for saison, group in unmatched.groupby("saison"):
        jahr = int(saison[:4])
        players = pd.read_sql_query(
            """
            SELECT ps.player_id, t.name AS team_name,
                   COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name
            FROM kicker.player_season ps
            JOIN kicker.season s ON s.season_id = ps.season_id AND s.jahr = ? AND s.liga = 1
            JOIN kicker.player p ON p.player_id = ps.player_id
            LEFT JOIN kicker.team t ON t.team_id = ps.team_id
            """,
            conn, params=(jahr,),
        )
        if players.empty:
            continue
        players["norm_name"] = players["name"].apply(normalize_name)
        players["norm_team"] = players["team_name"].apply(normalize_name)

        for _, row in group.iterrows():
            target_name = normalize_name(row["spieler_name"])
            target_team = normalize_name(row["team_extern"])
            cands = players[players["norm_name"] == target_name]
            player_id, konfidenz = None, None
            if len(cands) == 1:
                player_id, konfidenz = cands.iloc[0]["player_id"], 75
            elif len(cands) > 1:
                team_match = cands[cands["norm_team"].apply(lambda t: bool(t) and (t in target_team or target_team in t))]
                if len(team_match) == 1:
                    player_id, konfidenz = team_match.iloc[0]["player_id"], 70
            if player_id:
                matches.append((player_id, row["player_extern"], konfidenz))

    if matches:
        conn.executemany(
            """
            INSERT INTO ligainsider.xref_player (player_id, quelle, externe_id, methode, konfidenz)
            VALUES (?, 'ligainsider', ?, 'name+verein_auto', ?)
            ON CONFLICT (player_id, quelle) DO NOTHING
            """,
            matches,
        )
        conn.commit()
    return len(matches)


def run(kategorie_filter: list[str] | None = None, match_only: bool = False, match: bool = True) -> tuple[int, int, int]:
    """Gibt (n_seiten, n_zeilen, n_matched) zurück. match_only=True überspringt
    das Parsen komplett (nur Namens-/Vereinsabgleich, wie main() mit --match).
    match=False lässt den abschließenden Abgleich nach dem Parsen weg (wie
    main() mit --no-match); bei match_only ignoriert."""
    conn = db.get_connection()
    try:
        if match_only:
            n_matched = match_ranking_players(conn)
            log.info("Matching: %d Ranking-Spieler neu mit kicker-IDs verknüpft", n_matched)
            return 0, 0, n_matched

        payloads = _latest_payloads(conn, kategorie_filter)
        if not payloads:
            log.warning("Keine Ranking-Rohpayloads vorhanden -- erst ligainsider_ranking_scraper.py laufen lassen")
            return 0, 0, 0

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
        log.info("Fertig: %d Seiten verarbeitet, %d Metrik-Zeilen gesamt", n_seiten, n_zeilen)

        n_matched = 0
        if match:
            n_matched = match_ranking_players(conn)
            log.info("Matching: %d Ranking-Spieler neu mit kicker-IDs verknüpft", n_matched)
        return n_seiten, n_zeilen, n_matched
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kategorie", action="append", help="Nur diese Kategorie(n); ohne Angabe alle gesammelten")
    parser.add_argument("--match", action="store_true", help="Nur den Namens-/Vereinsabgleich laufen lassen, kein Neu-Parsen der Rohpayloads")
    parser.add_argument("--no-match", action="store_true", help="Nach dem Parsen NICHT automatisch matchen")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s", stream=sys.stdout)

    n_seiten, _, _ = run(args.kategorie, match_only=args.match, match=not args.no_match)
    if not args.match and n_seiten == 0:
        return 1  # keine Rohpayloads vorhanden, siehe Warnung oben
    return 0


if __name__ == "__main__":
    sys.exit(main())
