#!/usr/bin/env python3
"""Vorberechnete Kaderbau-Grundlage (`kader_kandidat`, `torwart_trio`).

Warum dieser Job existiert: der Kandidaten-Pool für die Kaderoptimierung
zieht rund zwei Dutzend Merkmale aus vier angehängten Datenbanken zusammen
(kicker-Stammdaten, understat-Prozessdaten, LigaInsider-Positionslabel und
-Rankings, planner-Modellwerte). Solange das bei jedem Optimierungslauf ad
hoc per SQL neu gebaut wird, ist jede Runde eine neue Gelegenheit, es anders
oder unvollständig zu machen.

Genau das ist real passiert: ein Sweep über die Torwart-Trio-Varianten
(Regel 1 in `kaderregel`) prüfte nur **5 von 18** möglichen Vereinen, weil
die Kandidatenliste von Hand in ein Wegwerf-Skript getippt statt aus den
Daten erzeugt wurde -- unter den übersehenen war das mit 3,4 Mio.
günstigste Trio gegenüber 4,6 Mio. beim damals gewählten. Die Lehre steckt
in `torwart_trio`: die Tabelle enthält per Konstruktion *jeden* Verein mit
mindestens drei Torhütern, und `kicker_validate.py` prüft das nach.

`kader_kandidat` führt zusätzlich die Bootstrap-Kennzahlen der Zielliga mit
(Spielzahl, Mittelwert, Streuung, Startelf-Wahrscheinlichkeit, Flag für
echte vs. geschätzte Historie). Damit ist beim Kaderbau ohne Zusatzabfrage
sichtbar, wessen Werte gemessen sind -- der fehlende Liga-Filter im
Simulator war ein realer Bug (Liga-2/3-Punkte zählten wie Bundesligapunkte,
siehe `optimizer_simulator.py`-Moduldocstring), und diese Spalten machen
einen Rückfall sofort erkennbar.

Batch-Job, nach jedem Lauf der Modelle (`analysis_*.py`) neu ausführen:
    python3 optimizer_kaderbasis.py
"""
from __future__ import annotations

from itertools import combinations

import sqlite3
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import db
from optimizer_simulator import load_bootstrap_pools

SEASON_ID = "se-k00012026"
LIGA = 1
QUELLJAHR = 2025  # Vorsaison für LigaInsider-/understat-Merkmale
GK_TRIO_GROESSE = 3


def lade_kandidaten(conn: sqlite3.Connection) -> pd.DataFrame:
    """Stammdaten + Modellwerte + Regel-Merkmale in einer Zeile je Spieler."""
    pool = pd.read_sql_query(
        """
        SELECT ps.player_id,
               COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name,
               ps.position, ps.team_id, t.name AS team_name, ps.market_value,
               g.punkteausbeute_final AS punkteausbeute,
               e.einsatzsicherheit_score AS einsatzsicherheit
        FROM kicker.player_season ps
        JOIN kicker.player p ON p.player_id = ps.player_id
        LEFT JOIN kicker.team t ON t.team_id = ps.team_id
        LEFT JOIN model_gesamteinschaetzung g
               ON g.player_id = ps.player_id AND g.season_id = ps.season_id
        LEFT JOIN model_einsatzzeit_prediction e
               ON e.player_id = ps.player_id AND e.season_id = ps.season_id
        JOIN kicker.season s ON s.season_id = ps.season_id
        WHERE ps.season_id = ? AND s.liga = ? AND ps.market_value > 0
        """,
        conn, params=(SEASON_ID, LIGA),
    )

    # LigaInsider-Positionslabel (Regel 2: Innen- vs. Aussenverteidiger).
    # Je Spieler die Position mit den meisten Einsaetzen -- LigaInsider fuehrt
    # denselben Spieler in mehreren Kategorien, teils mit abweichender Rolle.
    li = pd.read_sql_query(
        """
        SELECT xp.player_id, r.position AS li_position, MAX(r.einsaetze) AS einsaetze
        FROM ligainsider.ranking r
        JOIN ligainsider.xref_player xp
          ON xp.quelle = 'ligainsider' AND xp.externe_id = r.player_extern
        WHERE r.liga = ? AND CAST(SUBSTR(r.saison, 1, 4) AS INTEGER) = ?
        GROUP BY xp.player_id, r.position
        """,
        conn, params=(LIGA, QUELLJAHR),
    )
    if not li.empty:
        li = li.sort_values("einsaetze", ascending=False).drop_duplicates("player_id")
        pool = pool.merge(li[["player_id", "li_position"]], on="player_id", how="left")
    else:
        pool["li_position"] = None

    # understat: xG/xA je 90 + Standardschuetze (Regel 7)
    us = pd.read_sql_query(
        """
        SELECT xp.kicker_player_id AS player_id, v.xg_pro_90, v.xa_pro_90
        FROM v_us_spieler_saison v
        JOIN understat.xref_player xp ON xp.understat_player_id = v.understat_player_id
        WHERE v.season = ?
        """,
        conn, params=(QUELLJAHR,),
    )
    pool = pool.merge(us, on="player_id", how="left")

    std = pd.read_sql_query(
        "SELECT player_id, elfmeter_tore, freistoss_tore FROM v_us_standards WHERE season = ?",
        conn, params=(QUELLJAHR,),
    )
    pool = pool.merge(std, on="player_id", how="left")
    pool["standard_schuetze"] = (
        (pool["elfmeter_tore"].fillna(0) > 0) | (pool["freistoss_tore"].fillna(0) > 0)
    ).astype(int)

    # Weisse-Weste-Quote des Vereins (Regel 12)
    tk = pd.read_sql_query(
        "SELECT team_id, weisse_westen_quote FROM v_team_kennzahlen WHERE season = ?",
        conn, params=(QUELLJAHR,),
    )
    pool = pool.merge(tk, on="team_id", how="left")
    return pool


def ergaenze_bootstrap(conn: sqlite3.Connection, pool: pd.DataFrame) -> pd.DataFrame:
    """Kennzahlen der liga-gefilterten Bootstrap-Samples -- dieselbe Quelle,
    die der Simulator benutzt, damit Kaderbau und Simulation nicht auf
    unterschiedliche Zahlen schauen."""
    pools = load_bootstrap_pools(conn, dict(zip(pool["player_id"], pool["position"])), liga=LIGA)
    rows = []
    for pid in pool["player_id"]:
        p = pools[pid]
        s = p.samples if len(p.samples) else np.array([0.0])
        echt = bool(p.status_p)
        rows.append({
            "player_id": pid,
            # Bei Fallback ist die Samplezahl die des Positionspools, nicht die
            # eigene -- dann hier bewusst 0, sonst suggeriert sie Datenbasis,
            # die der Spieler gar nicht hat.
            "n_spiele_liga": int(len(s)) if echt else 0,
            "mittel_punkte": float(s.mean()),
            "streuung_punkte": float(s.std()),
            "p_startelf": float(p.status_p.get("STARTER", 0.0)) if echt else None,
            "hat_echte_historie": int(echt),
        })
    return pool.merge(pd.DataFrame(rows), on="player_id", how="left")


def lade_einsatzverein(conn: sqlite3.Connection) -> dict[str, str]:
    """Spieler, deren tatsächlicher Einsatzverein von der kicker-Registrierung
    abweicht (annotation 'einsatzverein'). Die kicker-Saisondatei ist eine
    Registrierungs-Momentaufnahme (PROJECT_CONTEXT.md Abschnitt 2) und bildet
    späte Leihen und Ligaabgänge nicht ab -- für das Torwart-Trio ist das
    entscheidend, weil ein Trio nur dann Versicherung ist, wenn alle drei
    tatsächlich beim selben Verein spielen."""
    rows = pd.read_sql_query(
        """
        SELECT entity_id AS player_id, wert FROM annotation
        WHERE entity_typ = 'player' AND schluessel = 'einsatzverein' AND gueltig_bis IS NULL
        """,
        conn,
    )
    return dict(zip(rows["player_id"], rows["wert"]))


def baue_trios(pool: pd.DataFrame, einsatzverein: dict[str, str] | None = None) -> pd.DataFrame:
    """Für JEDEN Verein mit mindestens drei Torhütern das beste Trio.
    Vollständig per Konstruktion -- das ist der Punkt dieser Funktion.

    Der Stammkeeper wird über die **Punkteprognose** bestimmt, nicht über
    den Marktwert. Die naheliegende Annahme "teuerster Torhüter ist die
    Nummer eins" ist real falsch: bei Eintracht Frankfurt ist Zetterer
    (1,5 Mio., ~108 Punkte) deutlich besser als der teurere Kaua Santos
    (2,4 Mio., ~41 Punkte). Mit der Marktwert-Heuristik wäre Frankfurt in
    dieser Tabelle mit einem schlechten und zugleich teureren Trio gelandet
    und aus dem Vergleich gefallen -- derselbe Fehlertyp wie die von Hand
    getippte Kandidatenliste, nur eine Ebene tiefer.

    Zwei Korrekturen, aufgefallen am VfB Stuttgart:

    1. **Alle Dreier-Teilmengen werden aufgezählt, nicht "Bester plus die
       zwei Billigsten".** Stuttgart hat vier Torhüter. Die alte Regel nahm
       Bredlow (Vertreter zum Saisonstart) als Stamm und füllte mit den zwei
       billigsten auf -- und ließ damit ausgerechnet Dennis Seimen draußen,
       der ab Ende September wieder die Nummer eins ist. Das Trio kostete
       nur 1,8 Mio., deckte aber 29 von 34 Spieltagen nicht ab.
    2. **Der Wert eines Trios sind die Punkte ALLER DREI, nicht die des
       Stammkeepers.** Innerhalb eines Vereins schließen die drei einander
       aus -- pro Spieltag hütet genau einer das Tor --, ihre Saison-
       erwartungen liegen also auf disjunkten Zeiträumen und dürfen addiert
       werden. Genau das ist der Sinn der Trio-Regel: egal wer spielt, man
       hat ihn. Nur mit dieser Bewertung fällt ein Trio, das den eigentlichen
       Stammtorwart auslässt, im Vergleich auch durch.

    Zwei Grenzen dieser Bewertung, bewusst in Kauf genommen:

    - `trio_punkte` ist eine OBERGRENZE, keine Punktprognose. Die drei
      Einzelprognosen entstehen unabhängig voneinander und partitionieren die
      Saison nicht sauber -- ein 'gesetzter' Stammkeeper (P 0,85) und ein
      'aufwärts'-Vertreter (P 0,65) ergeben zusammen mehr als eine Saison.
      Wo der Wechsel belegt ist (Stuttgart: Seimen bis Ende September
      verletzt, Bredlow vertritt), trifft die Summe zu; wo der Ersatzkeeper
      nur eine unabhängige Prognose hat, überschätzt sie. Für die REIHENFOLGE
      ist das unkritisch, weil der Stammkeeper das Verhältnis dominiert.
    - Punkte je Trio-Million kann ein teures Trio bevorzugen, wenn der
      Ersatzkeeper selbst ein gutes Verhältnis hat (Frankfurt: 6,1 Mio., weil
      Kaua Santos mitgenommen wird). Ob das Geld dort besser liegt als bei
      einem Feldspieler, entscheidet nicht diese Tabelle, sondern der
      Budget-Abgleich im Solver (`gk_trio_same_club` in
      optimizer_squad_solver.py) nach dem Äquimarginalprinzip."""
    einsatzverein = einsatzverein or {}
    gk = pool[pool["position"] == "GOALKEEPER"].copy()
    # Gruppiert wird nach dem TATSÄCHLICHEN Einsatzverein, nicht nach der
    # kicker-Registrierung: ein Leihspieler bildet mit den Ersatzkeepern
    # seines neuen Vereins ein echtes Trio, auch wenn er im Spiel formal noch
    # beim alten Verein geführt wird (Fall Atubolu: bei Freiburg registriert,
    # spielt für Frankfurt). Ligaabgänge ('KEINER') fallen ganz heraus --
    # sie hüten nirgends mehr ein Tor.
    gk["einsatz_team"] = [einsatzverein.get(pid, tid) for pid, tid in zip(gk["player_id"], gk["team_id"])]
    gk = gk[gk["einsatz_team"] != "KEINER"]
    zeilen = []
    for team_id, g in gk.groupby("einsatz_team"):
        if len(g) < GK_TRIO_GROESSE:
            continue
        g = g.sort_values("punkteausbeute", ascending=False, na_position="last")
        g["pkt"] = g["punkteausbeute"].fillna(0.0).astype(float)

        # Vollständige Aufzählung aller Dreier-Teilmengen. Bei höchstens fünf
        # Torhütern je Verein sind das maximal zehn Kombinationen -- billig
        # genug, um nicht zu heuristisieren.
        bestes = None
        for idx in combinations(range(len(g)), GK_TRIO_GROESSE):
            kandidat = g.iloc[list(idx)]
            kosten = int(kandidat["market_value"].sum())
            if kosten <= 0:
                continue
            punkte = float(kandidat["pkt"].sum())
            quote = punkte / (kosten / 1e6)
            if bestes is None or quote > bestes[0]:
                bestes = (quote, kandidat, kosten, punkte)
        if bestes is None:
            continue
        quote, trio, kosten, trio_punkte = bestes

        # Stammkeeper ist der punktstärkste im GEWÄHLTEN Trio -- er trägt den
        # Löwenanteil und bestimmt die Weiße-Weste-Quote.
        stamm = trio.sort_values("pkt", ascending=False).iloc[0]
        zeilen.append({
            "team_id": team_id, "team_name": g["team_name"].mode().iloc[0], "n_torhueter": len(g),
            "stamm_player_id": stamm["player_id"], "stamm_name": stamm["name"],
            "stamm_market_value": int(stamm["market_value"]), "stamm_punkte": float(stamm["pkt"]),
            "trio_player_ids": ",".join(trio["player_id"]),
            "trio_kosten": kosten,
            "trio_punkte": trio_punkte,
            "punkte_je_trio_mio": quote,
            "weisse_westen_quote": stamm["weisse_westen_quote"],
        })
    return pd.DataFrame(zeilen)


def schreibe(pool: pd.DataFrame, trios: pd.DataFrame) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = db.get_connection()
    conn.execute("DELETE FROM kader_kandidat WHERE season_id = ?", (SEASON_ID,))
    conn.executemany(
        """
        INSERT INTO kader_kandidat
            (player_id, season_id, name, position, team_id, team_name, market_value,
             punkteausbeute, einsatzsicherheit, li_position, standard_schuetze,
             weisse_westen_quote, xg_pro_90, xa_pro_90, n_spiele_liga, mittel_punkte,
             streuung_punkte, p_startelf, hat_echte_historie, computed_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (r.player_id, SEASON_ID, r["name"], r.position, r.team_id, r.team_name,
             int(r.market_value), _f(r.punkteausbeute), _f(r.einsatzsicherheit),
             r.li_position if pd.notna(r.li_position) else None, int(r.standard_schuetze),
             _f(r.weisse_westen_quote), _f(r.xg_pro_90), _f(r.xa_pro_90),
             int(r.n_spiele_liga), _f(r.mittel_punkte), _f(r.streuung_punkte),
             _f(r.p_startelf), int(r.hat_echte_historie), now)
            for _, r in pool.iterrows()
        ],
    )
    conn.execute("DELETE FROM torwart_trio WHERE season_id = ?", (SEASON_ID,))
    conn.executemany(
        """
        INSERT INTO torwart_trio
            (team_id, season_id, team_name, n_torhueter, stamm_player_id, stamm_name,
             stamm_market_value, stamm_punkte, trio_player_ids, trio_kosten,
             trio_punkte, punkte_je_trio_mio, weisse_westen_quote, computed_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (r.team_id, SEASON_ID, r.team_name, int(r.n_torhueter), r.stamm_player_id,
             r.stamm_name, int(r.stamm_market_value), _f(r.stamm_punkte),
             r.trio_player_ids, int(r.trio_kosten), _f(r.trio_punkte), _f(r.punkte_je_trio_mio),
             _f(r.weisse_westen_quote), now)
            for _, r in trios.iterrows()
        ],
    )
    conn.commit()
    conn.close()


def _f(v):
    return float(v) if pd.notna(v) else None


def main() -> None:
    conn = db.get_connection()
    pool = lade_kandidaten(conn)
    print(f"Kandidaten (Liga {LIGA}, {SEASON_ID}): {len(pool)}")
    pool = ergaenze_bootstrap(conn, pool)
    echt = int(pool["hat_echte_historie"].sum())
    print(f"  davon mit eigener Liga-{LIGA}-Historie: {echt}, mit Fallback: {len(pool) - echt}")

    ev = lade_einsatzverein(conn)
    if ev:
        print(f"Abweichender Einsatzverein laut Annotation: {len(ev)} Spieler "
              f"({sum(1 for v in ev.values() if v == 'KEINER')} Ligaabgänge)")
    trios = baue_trios(pool, ev)
    gk = pool[pool["position"] == "GOALKEEPER"]
    _et = [ev.get(p, t) for p, t in zip(gk["player_id"], gk["team_id"])]
    gk = gk.assign(_et=_et)
    gk = gk[gk["_et"] != "KEINER"]
    moeglich = int((gk.groupby("_et").size() >= GK_TRIO_GROESSE).sum())
    print(f"Torwart-Trios: {len(trios)} von {moeglich} möglichen Vereinen "
          f"({'vollständig' if len(trios) == moeglich else 'UNVOLLSTÄNDIG'})")
    if not trios.empty:
        best = trios.sort_values("punkte_je_trio_mio", ascending=False).head(3)
        for _, r in best.iterrows():
            print(f"   bestes Verhältnis: {r.team_name:22s} Trio {r.trio_kosten/1e6:.1f} Mio, "
                  f"{r.punkte_je_trio_mio:.1f} Pkt/Mio")

    schreibe(pool, trios)
    print(f"-> kader_kandidat ({len(pool)}) und torwart_trio ({len(trios)}) geschrieben.")
    conn.close()


if __name__ == "__main__":
    main()
