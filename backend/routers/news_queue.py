"""Meldungen-Prüfliste (LigaInsider, PROJECT_CONTEXT.md 5.1).

Dünner Wrapper um ligainsider_confirm.py (Repo-Root) -- die Logik lebt
dort, CLI und API teilen sich dieselbe Bestätigungsfunktion, kein zweiter
Weg ins annotation-Schema. Sammeln/Extrahieren laufen als eigene Skripte
(ligainsider_scraper.py, ligainsider_extract.py), nicht über die API --
genau wie in kicker-manager.
"""
from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import db
from ligainsider_confirm import accept, suggest_matches

router = APIRouter(prefix="/api/news-queue", tags=["news-queue"])


@router.get("")
def liste(status: str = Query("offen", pattern="^(offen|erledigt)$")):
    verarbeitet = 0 if status == "offen" else 1
    conn = db.get_connection()
    try:
        rows = pd.read_sql_query(
            """
            SELECT m.id AS meldung_id, m.player_extern, m.spieler_name, m.team_extern,
                   m.status_code, m.grund, m.rohtext, m.abgerufen_am,
                   xp.player_id AS zugeordnet_player_id
            FROM ligainsider.meldung m
            LEFT JOIN ligainsider.xref_player xp ON xp.quelle='ligainsider' AND xp.externe_id = m.player_extern
            WHERE m.quelle = 'ligainsider' AND m.verarbeitet = ?
            ORDER BY m.id DESC
            """,
            conn, params=(verarbeitet,),
        )
        if verarbeitet == 0:
            suggestions = suggest_matches(conn)[["meldung_id", "suggested_player_id", "confidence"]]
            rows = rows.merge(suggestions, on="meldung_id", how="left")
        rows = rows.astype(object).where(pd.notna(rows), None)
        return {"n": len(rows), "meldungen": rows.to_dict("records")}
    finally:
        conn.close()


class BestaetigenEingabe(BaseModel):
    player_id: str
    methode: str = "manuell"


@router.post("/{meldung_id}/confirm")
def bestaetigen(meldung_id: int, eingabe: BestaetigenEingabe):
    conn = db.get_connection()
    try:
        try:
            accept(conn, meldung_id, eingabe.player_id, eingabe.methode)
        except ValueError as e:
            raise HTTPException(404, str(e))
        return {"status": "bestaetigt"}
    finally:
        conn.close()


class MassenbestaetigenEingabe(BaseModel):
    min_confidence: float = 0.9


@router.post("/massenbestaetigen")
def massenbestaetigen(eingabe: MassenbestaetigenEingabe):
    conn = db.get_connection()
    try:
        suggestions = suggest_matches(conn)
        confident = suggestions[suggestions["confidence"] >= eingabe.min_confidence]
        for _, r in confident.iterrows():
            accept(conn, int(r["meldung_id"]), r["suggested_player_id"], method="name+verein")
        return {"n": len(confident)}
    finally:
        conn.close()


@router.post("/{meldung_id}/reject")
def ablehnen(meldung_id: int):
    conn = db.get_connection()
    try:
        cur = conn.execute("UPDATE ligainsider.meldung SET verarbeitet = 1 WHERE id = ?", (meldung_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "Meldung nicht gefunden")
        return {"status": "abgelehnt"}
    finally:
        conn.close()
