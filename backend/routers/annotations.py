"""Annotationen -- Kapitäne, Schützen, Talente, Vertragsenden etc.
(PROJECT_CONTEXT.md Abschnitt 6). Landen ausschließlich in planner.db.

Historisierung statt Update: ein neuer Wert schließt die alte Zeile über
gueltig_bis, statt sie zu überschreiben -- sonst lässt sich im Rückblick
nicht rekonstruieren, wann z. B. die Elfmeterhoheit gewechselt hat.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import db

router = APIRouter(prefix="/api/annotations", tags=["annotations"])


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.get("/types")
def typen():
    conn = db.get_connection()
    try:
        rows = conn.execute("SELECT * FROM annotation_typ ORDER BY schluessel").fetchall()
        return {"typen": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.get("")
def liste(entity_typ: str = Query(...), entity_id: str = Query(...)):
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, entity_typ, entity_id, schluessel, wert, konfidenz,
                   gueltig_ab, gueltig_bis, quelle, notiz, erfasst_am
            FROM annotation
            WHERE entity_typ = ? AND entity_id = ?
            ORDER BY schluessel, gueltig_ab DESC
            """,
            (entity_typ, entity_id),
        ).fetchall()
        return {"annotationen": [dict(r) for r in rows]}
    finally:
        conn.close()


class AnnotationEingabe(BaseModel):
    entity_typ: str
    entity_id: str
    schluessel: str
    wert: str | None = None
    konfidenz: int | None = None
    quelle: str | None = None
    notiz: str | None = None


@router.post("")
def speichern(eingabe: AnnotationEingabe):
    conn = db.get_connection()
    try:
        typ = conn.execute(
            "SELECT entity_typ FROM annotation_typ WHERE schluessel = ?", (eingabe.schluessel,)
        ).fetchone()
        if typ is None:
            raise HTTPException(422, f"Unbekannter Schlüssel: {eingabe.schluessel}")
        if typ["entity_typ"] != eingabe.entity_typ:
            raise HTTPException(
                422,
                f"Schlüssel '{eingabe.schluessel}' gehört zu entity_typ='{typ['entity_typ']}', "
                f"nicht '{eingabe.entity_typ}'",
            )

        now = _utcnow()
        conn.execute("BEGIN")
        try:
            conn.execute(
                """
                UPDATE annotation SET gueltig_bis = ?
                WHERE entity_typ = ? AND entity_id = ? AND schluessel = ? AND gueltig_bis IS NULL
                """,
                (now, eingabe.entity_typ, eingabe.entity_id, eingabe.schluessel),
            )
            conn.execute(
                """
                INSERT INTO annotation
                    (entity_typ, entity_id, schluessel, wert, konfidenz, gueltig_ab, gueltig_bis, quelle, notiz, erfasst_am)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    eingabe.entity_typ, eingabe.entity_id, eingabe.schluessel, eingabe.wert,
                    eingabe.konfidenz, now, eingabe.quelle, eingabe.notiz, now,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {"status": "gespeichert", "gueltig_ab": now}
    finally:
        conn.close()
