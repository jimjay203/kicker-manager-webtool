"""Kader-Editor -- CRUD auf Szenarien, Solver-Vorschlag, Simulation
(PROJECT_CONTEXT.md Abschnitt 6/9.3/9.4).

Solver-Vorschlag committet nichts, bis /uebernehmen aufgerufen wird
(entspricht der Magenta-Markierung "unbestätigt" in kicker-manager --
dieses Grundgerüst hat noch kein eigenes Unbestätigt-Konzept im Frontend,
der Endpoint selbst schreibt aber genauso wenig vorzeitig).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import db
from optimizer_simulator import load_bootstrap_pools, simulate_season_totals, summarize
from optimizer_squad_solver import DEFAULT_QUOTAS, solve_alternatives

router = APIRouter(prefix="/api/squad", tags=["squad"])

# PROJECT_CONTEXT.md 3.1
BUDGET_JE_LIGA = {1: 42_500_000, 2: 10_000_000, 3: 6_000_000}
QUOTEN = DEFAULT_QUOTAS
INJURY_EXCLUDE_STATUS = ("verletzung", "sperre")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_pool(conn: sqlite3.Connection, liga: int) -> pd.DataFrame:
    rows = conn.execute(
        """
        SELECT ps.player_id, v.name, ps.position AS position_2026, ps.team_id AS team_id_2026,
               v.team_name AS verein_2026, ps.market_value AS market_value_2026,
               v.predicted_points AS predicted_points_2026, la.wert AS ligainsider_status
        FROM kicker.player_season ps
        JOIN kicker.season s ON s.season_id = ps.season_id
        JOIN v_kaufliste v ON v.player_id = ps.player_id AND v.season_id = ps.season_id
        LEFT JOIN annotation la
               ON la.entity_id = ps.player_id AND la.entity_typ='player'
              AND la.schluessel='ligainsider_status' AND la.gueltig_bis IS NULL
        WHERE s.jahr = 2026 AND s.liga = ? AND ps.team_id IS NOT NULL
        """,
        (liga,),
    ).fetchall()
    df = pd.DataFrame([dict(r) for r in rows])
    if df.empty:
        return df
    return df.dropna(subset=["predicted_points_2026", "market_value_2026"])


def _squad_of_szenario(conn: sqlite3.Connection, szenario_id: int) -> pd.DataFrame:
    rows = conn.execute(
        """
        SELECT sp.player_id, v.name, v.position AS position_2026, v.team_id AS team_id_2026,
               v.team_name AS verein_2026, v.market_value AS market_value_2026,
               v.predicted_points AS predicted_points_2026
        FROM szenario_spieler sp
        JOIN szenario sz ON sz.id = sp.szenario_id
        JOIN v_kaufliste v ON v.player_id = sp.player_id AND v.season_id = sz.season_id
        WHERE sp.szenario_id = ?
        """,
        (szenario_id,),
    ).fetchall()
    return pd.DataFrame([dict(r) for r in rows])


class SzenarioEingabe(BaseModel):
    name: str
    liga: int = 1
    saison: int = 2026


@router.get("/scenarios")
def liste(liga: int = Query(1, ge=1, le=3), saison: int = Query(2026, ge=2020)):
    season_id = f"se-k{liga:04d}{saison:04d}"
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT sz.id, sz.name, sz.season_id, sz.notiz, sz.erstellt_am,
                   COUNT(ss.player_id) AS n_spieler
            FROM szenario sz
            LEFT JOIN szenario_spieler ss ON ss.szenario_id = sz.id
            WHERE sz.season_id = ?
            GROUP BY sz.id
            ORDER BY sz.erstellt_am DESC
            """,
            (season_id,),
        ).fetchall()
        return {"season_id": season_id, "szenarien": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.post("/scenarios")
def anlegen(eingabe: SzenarioEingabe):
    season_id = f"se-k{eingabe.liga:04d}{eingabe.saison:04d}"
    conn = db.get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO szenario (name, season_id, erstellt_am) VALUES (?, ?, ?)",
            (eingabe.name, season_id, _utcnow()),
        )
        conn.commit()
        return {"id": cur.lastrowid, "season_id": season_id}
    finally:
        conn.close()


@router.get("/scenarios/{szenario_id}")
def detail(szenario_id: int):
    conn = db.get_connection()
    try:
        sz = conn.execute("SELECT * FROM szenario WHERE id = ?", (szenario_id,)).fetchone()
        if sz is None:
            raise HTTPException(404, "Szenario nicht gefunden")
        liga = int(sz["season_id"][4:8])

        rows = conn.execute(
            """
            SELECT ps.player_id,
                   COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name,
                   ps.position, ps.team_id, t.name AS team_name, ps.market_value
            FROM szenario_spieler ss
            JOIN kicker.player_season ps ON ps.player_id = ss.player_id AND ps.season_id = ?
            JOIN kicker.player p ON p.player_id = ps.player_id
            LEFT JOIN kicker.team t ON t.team_id = ps.team_id
            WHERE ss.szenario_id = ?
            """,
            (sz["season_id"], szenario_id),
        ).fetchall()
        spieler = [dict(r) for r in rows]

        belegt = {pos: 0 for pos in QUOTEN}
        kosten = 0
        for s in spieler:
            if s["position"] in belegt:
                belegt[s["position"]] += 1
            kosten += s["market_value"] or 0

        budget = BUDGET_JE_LIGA[liga]
        return {
            "id": sz["id"], "name": sz["name"], "season_id": sz["season_id"], "liga": liga,
            "budget": budget, "kosten": kosten, "restbudget": budget - kosten,
            "quoten": QUOTEN, "belegt": belegt, "spieler": spieler,
        }
    finally:
        conn.close()


@router.post("/scenarios/{szenario_id}/players/{player_id}")
def spieler_hinzufuegen(szenario_id: int, player_id: str):
    conn = db.get_connection()
    try:
        if conn.execute("SELECT 1 FROM szenario WHERE id = ?", (szenario_id,)).fetchone() is None:
            raise HTTPException(404, "Szenario nicht gefunden")
        conn.execute(
            "INSERT INTO szenario_spieler (szenario_id, player_id) VALUES (?, ?) "
            "ON CONFLICT(szenario_id, player_id) DO NOTHING",
            (szenario_id, player_id),
        )
        conn.commit()
        return {"status": "hinzugefuegt"}
    finally:
        conn.close()


@router.delete("/scenarios/{szenario_id}/players/{player_id}")
def spieler_entfernen(szenario_id: int, player_id: str):
    conn = db.get_connection()
    try:
        conn.execute(
            "DELETE FROM szenario_spieler WHERE szenario_id = ? AND player_id = ?",
            (szenario_id, player_id),
        )
        conn.commit()
        return {"status": "entfernt"}
    finally:
        conn.close()


@router.post("/scenarios/{szenario_id}/solve")
def solve(szenario_id: int, n_alternativen: int = 3):
    """Unbestätigter Solver-Vorschlag -- committet nichts, bis /uebernehmen
    aufgerufen wird. Schließt Spieler mit LigaInsider-Status
    Verletzung/Sperre aus dem Vorschlagspool aus (bleibt in diesem
    Grundgerüst wirkungslos, solange kein Scraper ligainsider_status setzt --
    Struktur ist trotzdem vorhanden, siehe README.md)."""
    conn = db.get_connection()
    try:
        sz = conn.execute("SELECT * FROM szenario WHERE id = ?", (szenario_id,)).fetchone()
        if sz is None:
            raise HTTPException(404, "Szenario nicht gefunden")
        liga = int(sz["season_id"][4:8])
        pool = _load_pool(conn, liga)
        if pool.empty:
            raise HTTPException(422, "Kein Spielerpool für diese Liga/Saison")

        locked_squad = _squad_of_szenario(conn, szenario_id)
        locked_ids = set(locked_squad["player_id"]) if not locked_squad.empty else set()
        status = pool["ligainsider_status"].fillna("").str.split("|").str[0]
        excluded_ids = set(pool.loc[status.isin(INJURY_EXCLUDE_STATUS), "player_id"])

        results = solve_alternatives(
            pool, BUDGET_JE_LIGA[liga], QUOTEN,
            locked_ids=locked_ids, excluded_ids=excluded_ids, n_alternatives=n_alternativen,
        )
        return {
            "vorschlaege": [
                {
                    "total_points": float(r["total_points"]), "total_cost": float(r["total_cost"]),
                    "spieler": (lambda sub: sub.astype(object).where(pd.notna(sub), None).to_dict("records"))(
                        r["squad"][["player_id", "name", "position_2026", "verein_2026", "market_value_2026", "predicted_points_2026"]]
                    ),
                }
                for r in results
            ]
        }
    finally:
        conn.close()


class VorschlagUebernehmen(BaseModel):
    player_ids: list[str]


@router.post("/scenarios/{szenario_id}/uebernehmen")
def vorschlag_uebernehmen(szenario_id: int, eingabe: VorschlagUebernehmen):
    conn = db.get_connection()
    try:
        conn.execute("BEGIN")
        for pid in eingabe.player_ids:
            conn.execute(
                "INSERT INTO szenario_spieler (szenario_id, player_id) VALUES (?, ?) "
                "ON CONFLICT(szenario_id, player_id) DO NOTHING",
                (szenario_id, pid),
            )
        conn.execute("COMMIT")
        return {"status": "uebernommen", "n": len(eingabe.player_ids)}
    finally:
        conn.close()


@router.post("/scenarios/{szenario_id}/simulieren")
def simulieren(szenario_id: int, n_seasons: int = 3000):
    conn = db.get_connection()
    try:
        sz = conn.execute("SELECT * FROM szenario WHERE id = ?", (szenario_id,)).fetchone()
        if sz is None:
            raise HTTPException(404, "Szenario nicht gefunden")
        squad = _squad_of_szenario(conn, szenario_id)
        if len(squad) != 22:
            raise HTTPException(422, f"Kader hat {len(squad)}/22 Spieler -- erst vollständig besetzen")

        now = _utcnow()
        cur = conn.execute(
            "INSERT INTO simulation_lauf (szenario_id, status, n_seasons, gestartet_am) VALUES (?, 'running', ?, ?)",
            (szenario_id, n_seasons, now),
        )
        lauf_id = cur.lastrowid
        conn.commit()

        player_positions = dict(zip(squad["player_id"], squad["position_2026"]))
        pools = load_bootstrap_pools(conn, player_positions)
        totals = simulate_season_totals(squad, pools, n_seasons=n_seasons)
        summary = summarize(totals)

        conn.execute("BEGIN")
        conn.executemany(
            "INSERT INTO simulation_ergebnis (simulation_lauf_id, season_index, gesamtpunkte) VALUES (?, ?, ?)",
            [(lauf_id, i, float(t)) for i, t in enumerate(totals)],
        )
        conn.execute(
            "UPDATE simulation_lauf SET status='done', beendet_am=? WHERE id=?",
            (_utcnow(), lauf_id),
        )
        conn.execute("COMMIT")

        return {"simulation_lauf_id": lauf_id, "zusammenfassung": summary, "verteilung": [float(t) for t in totals]}
    finally:
        conn.close()
