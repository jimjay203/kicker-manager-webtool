"""Spielertabelle -- Kennzahlen kommen aus v_kaufliste (views.sql,
Repo-Root), nicht aus Python -- eine Definition, die auch andere Werkzeuge
lesen könnten. Preisresiduum/Prognosepunkte stammen aus den Batch-Läufen
analysis_price_residuals.py / analysis_points_forecast.py (Tabellen
model_price_prediction/model_points_prediction in planner.db) -- ohne
diese Läufe bleiben die Spalten NULL, die Seite funktioniert trotzdem.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

import db

router = APIRouter(prefix="/api/players", tags=["players"])

POSITIONS = ("GOALKEEPER", "DEFENDER", "MIDFIELDER", "FORWARD")


@router.get("")
def liste(liga: int = Query(1, ge=1, le=3), saison: int = Query(2026, ge=2020)):
    season_id = f"se-k{liga:04d}{saison:04d}"
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM v_kaufliste WHERE season_id = ? ORDER BY residual_pct ASC NULLS LAST",
            (season_id,),
        ).fetchall()
        return {"season_id": season_id, "liga": liga, "n": len(rows), "spieler": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.get("/kennzahlen")
def kennzahlen(liga: int = Query(1, ge=1, le=3), saison: int = Query(2026, ge=2020)):
    season_id = f"se-k{liga:04d}{saison:04d}"
    conn = db.get_connection()
    try:
        row = conn.execute(
            """
            SELECT COUNT(*) AS kandidaten,
                   AVG(residual_pct) AS median_residuum,
                   SUM(CASE WHEN residual_pct <= -0.20 THEN 1 ELSE 0 END) AS unterbewertet,
                   AVG(predicted_points) AS avg_prognosepunkte
            FROM v_kaufliste WHERE season_id = ?
            """,
            (season_id,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


@router.get("/{player_id}")
def detail(player_id: str, liga: int = Query(1, ge=1, le=3), saison: int = Query(2026, ge=2020)):
    season_id = f"se-k{liga:04d}{saison:04d}"
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM v_kaufliste WHERE player_id = ? AND season_id = ?",
            (player_id, season_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"Kein Spieler {player_id} in Saison {season_id}")
        spieler = dict(row)

        birthday = conn.execute("SELECT birthday FROM kicker.player WHERE player_id = ?", (player_id,)).fetchone()
        spieler["birthday"] = birthday["birthday"] if birthday else None

        punkte_historie = [
            dict(r) for r in conn.execute(
                """
                SELECT s.jahr, ps.rating_sum, ps.market_value
                FROM kicker.player_season ps
                JOIN kicker.season s ON s.season_id = ps.season_id
                WHERE ps.player_id = ?
                ORDER BY s.jahr
                """,
                (player_id,),
            ).fetchall()
        ]
        annotationen = [
            dict(r) for r in conn.execute(
                """
                SELECT schluessel, wert, konfidenz, gueltig_ab, gueltig_bis, quelle, notiz
                FROM annotation
                WHERE entity_typ = 'player' AND entity_id = ?
                ORDER BY schluessel, gueltig_ab DESC
                """,
                (player_id,),
            ).fetchall()
        ]

        return {**spieler, "punkte_historie": punkte_historie, "annotationen": annotationen}
    finally:
        conn.close()
