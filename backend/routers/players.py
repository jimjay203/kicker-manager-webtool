"""Spielertabelle -- Kennzahlen kommen aus den TEMP VIEWs in views.sql
(Repo-Root), nicht aus Python -- eine Definition, die auch andere Werkzeuge
(z. B. eine spätere Kommandozeile) lesen könnten.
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
            """
            SELECT ps.player_id, ps.season_id, s.liga, s.jahr, ps.position, ps.team_id,
                   t.name AS team_name,
                   COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name,
                   ps.market_value,
                   ppm.punkte_pro_million,
                   es.startelf_quote, es.einsatzquote
            FROM kicker.player_season ps
            JOIN kicker.season s ON s.season_id = ps.season_id
            JOIN kicker.player p ON p.player_id = ps.player_id
            LEFT JOIN kicker.team t ON t.team_id = ps.team_id
            LEFT JOIN v_punkte_pro_million ppm ON ppm.player_id = ps.player_id AND ppm.season_id = ps.season_id
            LEFT JOIN v_einsatzsicherheit es ON es.player_id = ps.player_id AND es.season_id = ps.season_id
            WHERE ps.season_id = ?
            ORDER BY ps.rating_sum DESC
            """,
            (season_id,),
        ).fetchall()
        return {"season_id": season_id, "liga": liga, "n": len(rows), "spieler": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.get("/{player_id}")
def detail(player_id: str, liga: int = Query(1, ge=1, le=3), saison: int = Query(2026, ge=2020)):
    season_id = f"se-k{liga:04d}{saison:04d}"
    conn = db.get_connection()
    try:
        row = conn.execute(
            """
            SELECT ps.player_id, ps.season_id, s.liga, s.jahr, ps.position, ps.team_id,
                   t.name AS team_name,
                   COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name,
                   p.birthday, ps.market_value, ps.herkunft,
                   ppm.punkte_pro_million,
                   es.startelf_quote, es.einsatzquote,
                   ag.verletzung, ag.sperre, ag.sonstige,
                   xg.goals_above_xg
            FROM kicker.player_season ps
            JOIN kicker.season s ON s.season_id = ps.season_id
            JOIN kicker.player p ON p.player_id = ps.player_id
            LEFT JOIN kicker.team t ON t.team_id = ps.team_id
            LEFT JOIN v_punkte_pro_million ppm ON ppm.player_id = ps.player_id AND ppm.season_id = ps.season_id
            LEFT JOIN v_einsatzsicherheit es ON es.player_id = ps.player_id AND es.season_id = ps.season_id
            LEFT JOIN v_ausfallgruende ag ON ag.player_id = ps.player_id AND ag.season_id = ps.season_id
            LEFT JOIN v_xg_differenz xg ON xg.player_id = ps.player_id AND xg.season = s.jahr
            WHERE ps.player_id = ? AND ps.season_id = ?
            """,
            (player_id, season_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"Kein Spieler {player_id} in Saison {season_id}")
        spieler = dict(row)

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
