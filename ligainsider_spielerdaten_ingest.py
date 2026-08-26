#!/usr/bin/env python3
"""LigaInsider-Spielerdaten je Spieltag extrahieren (Gegenstück zu
`ligainsider_spielerdaten_scraper.py`, Trennung Sammeln/Extrahieren wie bei
den beiden anderen LigaInsider-Pipelines, PROJECT_CONTEXT.md 5.1).

Liest die gesammelten Rohpayloads (`raw_payload`, kind
='ligainsider_spielerdaten') und schreibt eine Zeile je
(Spieler, Saison, Spieltag, Kennzahl) nach `spieler_spieltag`.

Struktur der Seite (gegen die echte Seite verifiziert): kein `<table>`,
sondern `div.data_column_row` je Zeile mit je 17 `div.data_column`. Die
erste Zeile ist die Kopfzeile, danach eine Zeile je Spieltag. Spalte 0
enthält "Spieltag | Position" ('2.|IV'), wobei 'B' Bank bedeutet und eine
fehlende Position "gar nicht im Kader". Quotenspalten stehen als
"95%|(53/56)" -- Prozentwert, Zähler und Nenner werden getrennt gespeichert,
weil erst der Nenner die Aktionsmenge zeigt (100 % aus 1/1 ist etwas
anderes als aus 12/12).

    python3 ligainsider_spielerdaten_ingest.py
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import datetime, timezone

from bs4 import BeautifulSoup

import db

log = logging.getLogger("ligainsider.spielerdaten_ingest")
KIND = "ligainsider_spielerdaten"

# Reihenfolge der 17 Spalten, wie sie in der Kopfzeile stehen. Spalte 0 ist
# Spieltag/Position, danach 16 Kennzahlen. Namen als slug, bewusst
# abgestimmt auf die Kategorien in `ranking` (ligainsider_ranking_ingest.py),
# damit Saison- und Spieltagsdaten vergleichbar bleiben.
METRIKEN = [
    "passquote", "zweikampfquote", "luftkampfquote", "tacklingquote",
    "fouls", "geklaerte-baelle", "abgefangene-baelle", "balleroberungen",
    "ballverluste", "erfolgreiche-dribblings", "torschussvorlagen",
    "grosschancen-kreiert", "torschuesse", "schussgenauigkeit",
    "error", "geblockte-baelle",
]

URL_RE = re.compile(r"/([a-z0-9\-]+)_(\d+)/(\w+)_daten/saison-(\d{4})-(\d{4})/")
LIGA_AUS_PFAD = {"bundesliga": 1, "2-bundesliga": 2, "3-liga": 3}


def _zahl(text: str) -> float | None:
    text = (text or "").strip().replace("%", "").replace(",", ".")
    if not text or text == "-":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_zelle(roh: str) -> tuple[float | None, float | None, float | None, float | None]:
    """-> (quote, zaehler, nenner, wert). Die Seite liefert je Zelle
    entweder "95%|(53/56)" (Quote mit Zähler/Nenner) oder einen nackten
    Zählwert wie "4". "-" bedeutet: keine Aktion / nicht gespielt."""
    teile = [t.strip() for t in (roh or "").split("|") if t.strip()]
    if not teile or teile == ["-"]:
        return None, None, None, None
    quote = zaehler = nenner = wert = None
    for t in teile:
        m = re.fullmatch(r"\((\d+)/(\d+)\)", t)
        if m:
            zaehler, nenner = float(m.group(1)), float(m.group(2))
        elif t.endswith("%"):
            quote = _zahl(t)
        elif t not in ("(-)", "-"):
            wert = _zahl(t)
    return quote, zaehler, nenner, wert


def parse_seite(html: str) -> tuple[list[dict], str | None]:
    """-> (Zeilen, Positionshinweis). Gibt eine Liste von dicts je
    (Spieltag, Metrik) zurück."""
    soup = BeautifulSoup(html, "html.parser")
    zeilen = soup.select("div.data_column_row")
    out: list[dict] = []
    for z in zeilen:
        zellen = [c.get_text("|", strip=True) for c in z.select("div.data_column")]
        if len(zellen) < len(METRIKEN) + 1:
            continue
        kopf = [t.strip() for t in zellen[0].split("|") if t.strip()]
        if not kopf:
            continue
        m = re.match(r"(\d+)\.", kopf[0])
        if not m:          # Kopfzeile ("Spieltag / Wettbewerb")
            continue
        spieltag = int(m.group(1))
        position = kopf[1] if len(kopf) > 1 else None
        for i, metrik in enumerate(METRIKEN, start=1):
            q, za, ne, we = parse_zelle(zellen[i])
            if q is None and za is None and we is None:
                continue   # nicht gespielt / keine Aktion -- keine Zeile schreiben
            out.append({
                "spieltag": spieltag, "position": position, "metrik": metrik,
                "quote": q, "zaehler": za, "nenner": ne, "wert": we,
            })
    return out, None


def run(nur_neu: bool = True) -> tuple[int, int]:
    conn = db.get_connection()
    # Je URL nur den jeweils neuesten Payload auswerten -- raw_payload ist
    # append-only (eine Zeile je geänderter Fassung), wie bei den anderen
    # Pipelines.
    payloads = conn.execute(
        """
        SELECT rp.url, rp.payload, rp.fetched_at
        FROM ligainsider.raw_payload rp
        JOIN (SELECT url, MAX(fetched_at) AS mx FROM ligainsider.raw_payload
              WHERE kind = ? GROUP BY url) neu
          ON neu.url = rp.url AND neu.mx = rp.fetched_at
        WHERE rp.kind = ?
        """,
        (KIND, KIND),
    ).fetchall()

    n_seiten = n_zeilen = 0
    jetzt = datetime.now(timezone.utc).isoformat()
    for url, payload, _ in payloads:
        m = URL_RE.search(url)
        if not m:
            log.warning(f"URL nicht deutbar, übersprungen: {url}")
            continue
        _slug, extern_id, ligapfad, von, bis = m.groups()
        liga = LIGA_AUS_PFAD.get(ligapfad)
        if liga is None:
            continue
        saison = f"{von}-{bis}"
        zeilen, _ = parse_seite(payload)
        if not zeilen:
            continue
        conn.executemany(
            """
            INSERT INTO ligainsider.spieler_spieltag
                (player_extern, saison, liga, spieltag, position, metrik,
                 quote, zaehler, nenner, wert, abgerufen_am)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT (player_extern, saison, liga, spieltag, metrik) DO UPDATE SET
                position = excluded.position, quote = excluded.quote,
                zaehler = excluded.zaehler, nenner = excluded.nenner,
                wert = excluded.wert, abgerufen_am = excluded.abgerufen_am
            """,
            [(extern_id, saison, liga, z["spieltag"], z["position"], z["metrik"],
              z["quote"], z["zaehler"], z["nenner"], z["wert"], jetzt) for z in zeilen],
        )
        n_seiten += 1
        n_zeilen += len(zeilen)
    conn.commit()
    conn.close()
    return n_seiten, n_zeilen


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    seiten, zeilen = run()
    log.info(f"{seiten} Seiten ausgewertet, {zeilen} Zeilen nach spieler_spieltag geschrieben.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
