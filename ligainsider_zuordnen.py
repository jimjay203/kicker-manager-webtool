#!/usr/bin/env python3
"""Offene kicker<->LigaInsider-Zuordnungen von Hand erledigen.

Warum ein eigenes Werkzeug: die vorhandene Bestätigungsstrecke
(`ligainsider_confirm.py`, Seite "Meldungen") hängt vollständig an der
`meldung`-Tabelle -- sie zeigt nur Spieler, zu denen LigaInsider eine
Verletzungs- oder Sperrmeldung veröffentlicht hat. Die Lücken aus dem
Kaderseiten-Abgleich (`ligainsider_kader_ingest.py`) haben aber gar keine
Meldung und tauchen dort deshalb nie auf.

Der automatische Abgleich deckt 93 % ab; der Rest sind Fälle, die bewusst
NICHT automatisch entschieden werden, weil eine Fehlzuordnung teurer wäre
als eine Lücke -- etwa "Jeff Chabot" (kicker) gegen "julian-chabot"
(LigaInsider) beim selben Verein: das kann derselbe Spieler unter anderem
Vornamen sein oder ein anderer. Solche Entscheidungen gehören zu einem
Menschen, nicht in eine Heuristik.

Vorschläge werden nach Vereinsgleichheit und Namensähnlichkeit sortiert,
geschrieben wird ausschließlich `xref_player` (über
`ligainsider_confirm.verknuepfe`, keine Statusmeldung).

    python3 ligainsider_zuordnen.py --liste
    python3 ligainsider_zuordnen.py --liste --min-punkte 20
    python3 ligainsider_zuordnen.py --zuordnen pl-k00xxxxxx 12583
    python3 ligainsider_zuordnen.py --ignorieren pl-k00xxxxxx
"""
from __future__ import annotations

import argparse
import difflib
import logging
import re
import sys
from datetime import date, datetime, timezone

import pandas as pd

import db
from ligainsider_confirm import verknuepfe
from ligainsider_kader_ingest import KIND, kompakt_translit, parse_kader

log = logging.getLogger("ligainsider.zuordnen")
SEASON_ID = "se-k00012026"
# Als "nicht zuordenbar" markierte Spieler -- als Annotation, damit die
# Entscheidung dokumentiert ist und beim nächsten Lauf nicht erneut auftaucht.
SCHLUESSEL_IGNORIERT = "ligainsider_ohne_zuordnung"


def offene(conn, min_punkte: float = 0.0) -> pd.DataFrame:
    return pd.read_sql_query(
        """
        SELECT k.player_id, k.name, k.team_name, k.position,
               k.market_value / 1e6 AS mio, k.punkteausbeute
        FROM kader_kandidat k
        LEFT JOIN ligainsider.xref_player xp
               ON xp.player_id = k.player_id AND xp.quelle = 'ligainsider'
        WHERE k.season_id = ?
          AND xp.player_id IS NULL
          AND COALESCE(k.punkteausbeute, 0) >= ?
          AND NOT EXISTS (
              SELECT 1 FROM annotation a
              WHERE a.entity_typ = 'player' AND a.entity_id = k.player_id
                AND a.schluessel = ? AND a.gueltig_bis IS NULL
          )
        ORDER BY k.punkteausbeute DESC
        """,
        conn, params=(SEASON_ID, min_punkte, SCHLUESSEL_IGNORIERT),
    )


def freie_ligainsider_spieler(conn) -> pd.DataFrame:
    """Alle auf den Kaderseiten gefundenen LigaInsider-Spieler, die noch
    keinem kicker-Spieler zugeordnet sind -- die Gegenseite der Lücke."""
    payloads = conn.execute(
        """
        SELECT rp.url, rp.payload FROM ligainsider.raw_payload rp
        JOIN (SELECT url, MAX(fetched_at) mx FROM ligainsider.raw_payload
              WHERE kind = ? GROUP BY url) n ON n.url = rp.url AND n.mx = rp.fetched_at
        WHERE rp.kind = ?
        """,
        (KIND, KIND),
    ).fetchall()
    belegt = {r[0] for r in conn.execute(
        "SELECT externe_id FROM ligainsider.xref_player WHERE quelle = 'ligainsider'").fetchall()}
    zeilen = []
    for url, payload in payloads:
        m = re.search(r"ligainsider\.de/([a-z0-9\-]+)/\d+/kader", url)
        verein = m.group(1).replace("-", " ") if m else ""
        for sp in parse_kader(payload):
            if sp["extern_id"] in belegt:
                continue
            zeilen.append({"extern_id": sp["extern_id"], "li_name": sp["name"], "li_verein": verein})
    return pd.DataFrame(zeilen)


def vorschlaege(kicker_name: str, kicker_team: str, frei: pd.DataFrame, n: int = 3) -> list[dict]:
    """Kandidaten nach Vereinsgleichheit (harte Vorsortierung) und
    Namensähnlichkeit. Vereinsgleichheit zuerst, weil ein Namensvergleich
    allein bei Kurzformen wie 'Chema' oder 'Miguel' beliebig danebengreift."""
    if frei.empty:
        return []
    team_k = kompakt_translit(kicker_team or "")
    kand = frei.copy()
    kand["gleicher_verein"] = kand["li_verein"].apply(
        lambda v: bool(team_k) and (kompakt_translit(v) in team_k or team_k in kompakt_translit(v)))
    kand["aehnlich"] = kand["li_name"].apply(
        lambda n_: difflib.SequenceMatcher(
            None, kompakt_translit(kicker_name), kompakt_translit(n_)).ratio())
    kand = kand.sort_values(["gleicher_verein", "aehnlich"], ascending=[False, False])
    return kand.head(n).to_dict("records")


def markiere_ignoriert(conn, player_id: str, notiz: str) -> None:
    heute = date.today().isoformat()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO annotation (entity_typ, entity_id, schluessel, wert, konfidenz,
                                gueltig_ab, quelle, notiz, erfasst_am)
        VALUES ('player', ?, ?, 'keine', 80, ?, 'ligainsider_zuordnen', ?, ?)
        """,
        (player_id, SCHLUESSEL_IGNORIERT, heute, notiz, now),
    )
    conn.commit()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--liste", action="store_true", help="Offene Fälle mit Vorschlägen anzeigen")
    p.add_argument("--min-punkte", type=float, default=0.0,
                   help="Nur Spieler ab dieser Punkteprognose (Reservisten ausblenden)")
    p.add_argument("--zuordnen", nargs=2, metavar=("PLAYER_ID", "LIGAINSIDER_ID"),
                   help="kicker player_id einer LigaInsider-ID zuordnen")
    p.add_argument("--ignorieren", metavar="PLAYER_ID",
                   help="Als dauerhaft nicht zuordenbar markieren")
    p.add_argument("--notiz", default="von Hand geprüft, kein LigaInsider-Eintrag gefunden")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    conn = db.get_connection()
    try:
        if args.zuordnen:
            player_id, extern_id = args.zuordnen
            name = conn.execute(
                "SELECT name FROM kader_kandidat WHERE player_id = ? AND season_id = ?",
                (player_id, SEASON_ID)).fetchone()
            if name is None:
                log.error(f"{player_id} ist kein Liga-1-Kaderspieler {SEASON_ID}")
                return 2
            verknuepfe(conn, extern_id, player_id, method="manuell", konfidenz=90)
            conn.commit()
            log.info(f"Verknüpft: {name[0]} ({player_id}) <-> LigaInsider {extern_id}, Konfidenz 90")
            return 0

        if args.ignorieren:
            markiere_ignoriert(conn, args.ignorieren, args.notiz)
            log.info(f"{args.ignorieren} als nicht zuordenbar markiert.")
            return 0

        off = offene(conn, args.min_punkte)
        if off.empty:
            log.info("Keine offenen Zuordnungen.")
            return 0
        frei = freie_ligainsider_spieler(conn)
        log.info(f"{len(off)} offene Zuordnung(en), {len(frei)} freie LigaInsider-Spieler\n")
        for _, r in off.iterrows():
            log.info(f"{r['name']}  ({r.team_name}, {r.position}, {r.mio:.1f} Mio, "
                     f"Prognose {r.punkteausbeute:.0f})")
            log.info(f"   player_id: {r.player_id}")
            vs = vorschlaege(r["name"], r.team_name, frei)
            if not vs:
                log.info("   keine Kandidaten")
            for v in vs:
                marke = "gleicher Verein" if v["gleicher_verein"] else "anderer Verein"
                log.info(f"   -> {v['li_name']:32s} id={v['extern_id']:8s} "
                         f"[{marke}, Ähnlichkeit {v['aehnlich']:.2f}]")
            log.info("")
        log.info("Zuordnen mit:  python3 ligainsider_zuordnen.py --zuordnen <player_id> <ligainsider_id>")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
