"""Meldungen-Prüfliste (LigaInsider, PROJECT_CONTEXT.md 5.1).

Der Scraper, der planner.meldung befüllt, ist nicht Teil dieses Auftrags
(siehe README.md "Nicht gebaut") -- die Tabelle bleibt bis dahin leer. Der
Bestätigungs-Rundlauf selbst (Meldung -> Annotation, verarbeitet=1) ist
bereits vollständig, damit ein späterer Auftrag nur noch den Scraper
anschließen muss.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import db

router = APIRouter(prefix="/api/news-queue", tags=["news-queue"])


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.get("")
def liste(status: str = Query("offen", pattern="^(offen|erledigt)$")):
    verarbeitet = 0 if status == "offen" else 1
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM meldung WHERE verarbeitet = ? ORDER BY id DESC",
            (verarbeitet,),
        ).fetchall()
        return {"n": len(rows), "meldungen": [dict(r) for r in rows]}
    finally:
        conn.close()


class BestaetigenEingabe(BaseModel):
    player_id: str
    schluessel: str = "ligainsider_status"


@router.post("/{meldung_id}/confirm")
def bestaetigen(meldung_id: int, eingabe: BestaetigenEingabe):
    conn = db.get_connection()
    try:
        meldung = conn.execute("SELECT * FROM meldung WHERE id = ?", (meldung_id,)).fetchone()
        if meldung is None:
            raise HTTPException(404, "Meldung nicht gefunden")

        now = _utcnow()
        wert = f"{meldung['status_code']}|{meldung['grund'] or ''}"
        conn.execute("BEGIN")
        try:
            conn.execute(
                """
                UPDATE annotation SET gueltig_bis = ?
                WHERE entity_typ = 'player' AND entity_id = ? AND schluessel = ? AND gueltig_bis IS NULL
                """,
                (now, eingabe.player_id, eingabe.schluessel),
            )
            cur = conn.execute(
                """
                INSERT INTO annotation
                    (entity_typ, entity_id, schluessel, wert, konfidenz, gueltig_ab, gueltig_bis, quelle, notiz, erfasst_am)
                VALUES ('player', ?, ?, ?, NULL, ?, NULL, 'ligainsider', ?, ?)
                """,
                (eingabe.player_id, eingabe.schluessel, wert, now, f"meldung #{meldung_id}", now),
            )
            conn.execute(
                "UPDATE meldung SET verarbeitet = 1, annotation_id = ? WHERE id = ?",
                (cur.lastrowid, meldung_id),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {"status": "bestaetigt", "annotation_id": cur.lastrowid}
    finally:
        conn.close()


@router.post("/{meldung_id}/reject")
def ablehnen(meldung_id: int):
    conn = db.get_connection()
    try:
        cur = conn.execute("UPDATE meldung SET verarbeitet = 1 WHERE id = ?", (meldung_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "Meldung nicht gefunden")
        return {"status": "abgelehnt"}
    finally:
        conn.close()
