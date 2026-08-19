"""Seite "Vereine" -- Was steuert der Verein bei?

Nur Liga 1 -- understat (Grundlage von v_team_kennzahlen) deckt nur die
Bundesliga ab, und das Werkzeug ist ohnehin auf Liga 1 eingeschränkt.
"""
from __future__ import annotations

from fastapi import APIRouter, Query

import db

router = APIRouter(prefix="/api/vereine", tags=["vereine"])


@router.get("")
def liste(liga: int = Query(1, ge=1, le=3)):
    conn = db.get_connection()
    try:
        season = conn.execute("SELECT jahr FROM kicker.season WHERE liga=? AND jahr=2025", (liga,)).fetchone()
        if season is None or liga != 1:
            return {"liga": liga, "vereine": [], "hinweis": "understat deckt nur Liga 1 ab"}

        rows = conn.execute(
            """
            SELECT vk.team_id, t.name, vk.spiele, vk.weisse_westen, vk.weisse_westen_quote,
                   vk.tore, vk.gegentore, vk.xga_schnitt, vk.xpts_differenz
            FROM v_team_kennzahlen vk
            JOIN kicker.team t ON t.team_id = vk.team_id
            WHERE vk.season = 2025
            ORDER BY vk.xpts_differenz DESC
            """
        ).fetchall()
        annotationen = conn.execute(
            "SELECT entity_id, schluessel, wert FROM annotation WHERE entity_typ='team' AND gueltig_bis IS NULL"
        ).fetchall()
        ann_by_team: dict[str, dict] = {}
        for a in annotationen:
            ann_by_team.setdefault(a["entity_id"], {})[a["schluessel"]] = a["wert"]

        vereine = []
        for r in rows:
            v = dict(r)
            v["annotationen"] = ann_by_team.get(v["team_id"], {})
            vereine.append(v)
        return {"liga": liga, "vereine": vereine}
    finally:
        conn.close()
