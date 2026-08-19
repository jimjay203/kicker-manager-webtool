"""Kader-Editor -- CRUD auf Szenarien (PROJECT_CONTEXT.md Abschnitt 6).

Solver-Vorschlag und Simulation sind nicht Teil dieses Auftrags (siehe
README.md "Nicht gebaut") -- dieser Router verwaltet nur die Kaderliste
selbst: anlegen, Spieler hinzufügen/entfernen, Budget-/Quotenstand lesen.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import db

router = APIRouter(prefix="/api/squad", tags=["squad"])

# PROJECT_CONTEXT.md 3.1
BUDGET_JE_LIGA = {1: 42_500_000, 2: 10_000_000, 3: 6_000_000}
QUOTEN = {"GOALKEEPER": 3, "DEFENDER": 7, "MIDFIELDER": 7, "FORWARD": 5}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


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
