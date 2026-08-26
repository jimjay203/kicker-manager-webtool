#!/usr/bin/env python3
"""LigaInsider-Kaderseiten auslesen und `xref_player` aufbauen.

Warum das nötig ist: die bisherige Verknüpfung kicker <-> LigaInsider
entstand als Nebenprodukt des Ranking-Ingests (`ligainsider_ranking_ingest.
match_ranking_players`) -- ein Spieler bekam nur dann eine ID, wenn er in
einer der Ranking-Kategorien auftauchte. Gemessene Folge: nur **296 von 581**
Liga-1-Spielern der Saison 2026/27 waren verknüpft. Die Lücke ist nicht
zufällig, sondern systematisch:

- Aufsteiger-Kader (Paderborn, Elversberg, Schalke = 74 Spieler) haben keine
  Liga-1-Ranking-Historie, und Liga-2-Rankings sind nicht gesammelt.
- Neuzugänge aus dem Ausland tauchen in keiner deutschen Ranking-Saison auf.
- Namensvarianten verhindern den Abgleich ("Minjae Kim" gegen "Min-Jae Kim",
  "Evan N'Dicka" gegen "Evan Ndicka").

Die Kaderseite eines Vereins (`/<slug>/<id>/kader/`) listet dagegen **jeden**
aktuellen Spieler mit seiner LigaInsider-ID, unabhängig von Ranking-Historie
-- 18 Abrufe statt Rateverfahren. Die Vereinsliste wird selbst aus der
Übersichtsseite gelesen, nicht hart hinterlegt, damit sie Auf-/Abstiege
automatisch mitmacht.

Für den Namensabgleich wird hier zusätzlich zur bestehenden
`normalize_name`-Form eine **Kompaktform** verglichen (alle Leer- und
Satzzeichen entfernt): "min-jae kim" und "minjae kim" werden dadurch gleich,
"Jeff Chabot" und "Julian Chabot" bleiben verschieden (an beiden Fällen
geprüft). Mehrdeutige Treffer werden bewusst NICHT automatisch übernommen,
sondern nur gezählt -- Fehlzuordnungen wären teurer als eine Lücke.

    python3 ligainsider_kader_ingest.py            # sammeln + zuordnen
    python3 ligainsider_kader_ingest.py --nur-zuordnen
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
import unicodedata
from datetime import datetime, timezone

import pandas as pd
from bs4 import BeautifulSoup

import db
from ligainsider_scraper import fetch, store_raw

log = logging.getLogger("ligainsider.kader_ingest")

KIND = "ligainsider_kader"
UEBERSICHT = "https://www.ligainsider.de/bundesliga/verletzte-und-gesperrte-spieler/"
TEAM_RE = re.compile(r"^/([a-z0-9\-]+)/(\d+)/?$")
SPIELER_RE = re.compile(r"^/([a-z0-9\-]+)_(\d+)/?$")
SEASON_ID = "se-k00012026"


TRANSLIT = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "ø": "oe", "å": "aa", "æ": "ae"}


def kompakt(name: str) -> str:
    """Vergleichsform ohne Leer- und Satzzeichen -- siehe Moduldocstring."""
    if not isinstance(name, str):
        return ""
    zerlegt = unicodedata.normalize("NFKD", name)
    ohne_akzente = "".join(c for c in zerlegt if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", ohne_akzente.casefold())


def kompakt_translit(name: str) -> str:
    """Zweite Vergleichsform mit deutscher/nordischer Umschrift statt
    Akzent-Entfernung. LigaInsider bildet Umlaute im URL-Slug als 'oe'/'ae'
    ab ("ransford-koenigsdoerffer"), die NFKD-Zerlegung dagegen als 'o'/'a'
    ("ransfordkonigsdorffer") -- ohne diese zweite Form scheitert der
    Abgleich an jedem Umlautnamen (real: Königsdörffer, Finkgräfe,
    Højlund)."""
    if not isinstance(name, str):
        return ""
    s = name.casefold()
    for a, b in TRANSLIT.items():
        s = s.replace(a, b)
    zerlegt = unicodedata.normalize("NFKD", s)
    ohne_akzente = "".join(c for c in zerlegt if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", ohne_akzente)


def token_menge(name: str) -> frozenset[str]:
    """Namensbestandteile als Menge -- für den Kurz-/Langnamen-Fall
    ("Romulo" gegen "Romulo Cardoso", "Isak Bergmann Johannesson" gegen
    "Isak Johannesson"). Nur mit Vereins-Absicherung verwendet, weil eine
    Teilmengenbeziehung allein zu leicht falsch trifft."""
    if not isinstance(name, str):
        return frozenset()
    zerlegt = unicodedata.normalize("NFKD", name.casefold())
    for a, b in TRANSLIT.items():
        zerlegt = zerlegt.replace(a, b)
    sauber = "".join(c for c in zerlegt if not unicodedata.combining(c))
    return frozenset(t for t in re.split(r"[^a-z0-9]+", sauber) if len(t) > 2)


def finde_vereine(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    teams: dict[str, str] = {}
    for a in soup.find_all("a", href=TEAM_RE):
        m = TEAM_RE.match(a.get("href"))
        if m:
            teams[m.group(2)] = m.group(1)
    return teams


def parse_kader(html: str) -> list[dict]:
    """(extern_id, slug, name) je Spieler der Kaderseite. Der Linktext
    enthält Name UND Position ohne Trennzeichen ("Finn Dahmen Torhüter") --
    die Position wird hier nicht ausgewertet, LigaInsider führt sie
    ohnehin sauberer in `ranking.position`."""
    soup = BeautifulSoup(html, "html.parser")
    gefunden: dict[str, dict] = {}
    for a in soup.find_all("a", href=SPIELER_RE):
        m = SPIELER_RE.match(a.get("href"))
        if not m:
            continue
        slug, extern_id = m.group(1), m.group(2)
        # Name aus dem Slug rekonstruieren -- robuster als der Linktext, der
        # Positionsbezeichnungen anhängt.
        name = slug.replace("-", " ")
        gefunden.setdefault(extern_id, {"extern_id": extern_id, "slug": slug, "name": name})
    return list(gefunden.values())


def sammeln() -> int:
    html = fetch(UEBERSICHT)
    vereine = finde_vereine(html)
    log.info(f"{len(vereine)} Vereine aus der Übersicht gelesen")
    neu = 0
    for tid, slug in vereine.items():
        url = f"https://www.ligainsider.de/{slug}/{tid}/kader/"
        try:
            seite = fetch(url)
        except Exception as exc:
            log.warning(f"  {slug}: FEHLER {exc}")
            continue
        conn = db.get_connection()
        try:
            if store_raw(conn, url, seite, datetime.now(timezone.utc).isoformat(), kind=KIND):
                neu += 1
            conn.commit()
        finally:
            conn.close()
        log.info(f"  {slug:30s} gesammelt")
    return neu


def zuordnen() -> tuple[int, int, int]:
    """-> (neu_verknuepft, mehrdeutig, ohne_treffer)."""
    conn = db.get_connection()
    payloads = conn.execute(
        """
        SELECT rp.url, rp.payload FROM ligainsider.raw_payload rp
        JOIN (SELECT url, MAX(fetched_at) mx FROM ligainsider.raw_payload
              WHERE kind = ? GROUP BY url) n ON n.url = rp.url AND n.mx = rp.fetched_at
        WHERE rp.kind = ?
        """,
        (KIND, KIND),
    ).fetchall()

    kader = pd.read_sql_query(
        """
        SELECT ps.player_id, ps.team_id, t.name AS team_name,
               COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name
        FROM kicker.player_season ps
        JOIN kicker.player p ON p.player_id = ps.player_id
        LEFT JOIN kicker.team t ON t.team_id = ps.team_id
        WHERE ps.season_id = ?
        """,
        conn, params=(SEASON_ID,),
    )
    kader["k"] = kader["name"].apply(kompakt)
    kader["kt"] = kader["name"].apply(kompakt_translit)
    kader["tok"] = kader["name"].apply(token_menge)
    kader["team_k"] = kader["team_name"].apply(kompakt_translit)
    schon = {r[0] for r in conn.execute(
        "SELECT externe_id FROM ligainsider.xref_player WHERE quelle = 'ligainsider'").fetchall()}
    belegt = {r[0] for r in conn.execute(
        "SELECT player_id FROM ligainsider.xref_player WHERE quelle = 'ligainsider'").fetchall()}

    treffer: list[tuple[str, str, str, int]] = []
    mehrdeutig = ohne = 0
    for url, payload in payloads:
        # Verein der Seite: aus dem URL-Slug, gegen die kicker-Vereinsnamen
        # abgeglichen. Nur nötig für den Teilmengen-Abgleich unten.
        m_team = re.search(r"ligainsider\.de/([a-z0-9\-]+)/\d+/kader", url)
        # Umschrift-Variante auch beim VEREIN: "1. FC Köln" ergibt sonst
        # "1fckoln", der LigaInsider-Slug aber "1fckoeln" -- derselbe
        # Umlaut-Fehler wie beim Spielernamen, eine Ebene höher.
        team_slug = kompakt_translit(m_team.group(1).replace("-", " ")) if m_team else ""
        for sp in parse_kader(payload):
            if sp["extern_id"] in schon:
                continue
            frei = kader[~kader["player_id"].isin(belegt)]
            # 1. exakte Kompaktform, 2. Umschrift-Variante -- beide sicher
            cands = frei[(frei["k"] == kompakt(sp["name"]))
                         | (frei["kt"] == kompakt_translit(sp["name"]))]
            methode, konfidenz = "kaderseite_auto", 80
            if len(cands) == 0 and team_slug:
                # 3. Kurz-/Langname, aber NUR bei passendem Verein
                tok = token_menge(sp["name"])
                if tok:
                    gleich_team = frei[frei["team_k"].apply(
                        lambda t: bool(t) and (t in team_slug or team_slug in t))]
                    cands = gleich_team[gleich_team["tok"].apply(
                        lambda kt: bool(kt) and (kt <= tok or tok <= kt))]
                    methode, konfidenz = "kaderseite_teilname", 70
            if len(cands) == 1:
                pid = cands.iloc[0]["player_id"]
                treffer.append((pid, sp["extern_id"], methode, konfidenz))
                belegt.add(pid)
                schon.add(sp["extern_id"])
            elif len(cands) > 1:
                mehrdeutig += 1
            else:
                ohne += 1
    if treffer:
        conn.executemany(
            """
            INSERT INTO ligainsider.xref_player (player_id, quelle, externe_id, methode, konfidenz)
            VALUES (?, 'ligainsider', ?, ?, ?)
            ON CONFLICT (player_id, quelle) DO NOTHING
            """,
            treffer,
        )
        conn.commit()
    conn.close()
    return len(treffer), mehrdeutig, ohne


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--nur-zuordnen", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if not args.nur_zuordnen:
        log.info(f"{sammeln()} neue Kaderseiten gesammelt.\n")
    neu, mehrdeutig, ohne = zuordnen()
    log.info(f"\nZuordnung: {neu} neu verknüpft, {mehrdeutig} mehrdeutig (übersprungen), {ohne} ohne kicker-Treffer")

    conn = db.get_connection()
    n, mit = conn.execute(
        """
        SELECT COUNT(*), SUM(CASE WHEN xp.externe_id IS NOT NULL THEN 1 ELSE 0 END)
        FROM kicker.player_season ps
        LEFT JOIN ligainsider.xref_player xp
               ON xp.player_id = ps.player_id AND xp.quelle = 'ligainsider'
        WHERE ps.season_id = ?
        """, (SEASON_ID,)).fetchone()
    conn.close()
    log.info(f"Abdeckung Liga-1-Kader {SEASON_ID}: {mit}/{n} ({mit / n * 100:.0f} %)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
