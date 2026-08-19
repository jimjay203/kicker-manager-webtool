"""Datenpflege -- letzter Abruf je Quelle, Trigger als Hintergrundtask.

Die eigentlichen Ingest-Läufe (kicker, understat, LigaInsider) sind nicht
Teil dieses Auftrags -- die Pipeline lebt in einem separaten Repo (siehe
PROJECT_CONTEXT.md Abschnitt 2). Dieser Router liest den vorhandenen Stand
aus kicker.raw_payload (echte Daten) und legt das Trigger-Muster
(In-Prozess-Task-Status, per Polling abgefragt -- kein Dauerprozess) bereits
als Platzhalter an, damit ein späterer Auftrag nur noch die tatsächliche
Abruflogik einsetzen muss, nicht die Anbindung.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

import db

router = APIRouter(prefix="/api/ingest-status", tags=["ingest-status"])

# In-Prozess-Status des zuletzt angestoßenen Laufs -- bewusst kein
# Dauerprozess und keine eigene DB-Tabelle dafür (anders als z. B.
# Annotationen): der Zustand ist flüchtig und muss einen Prozess-Neustart
# nicht überleben, siehe Muster in health-dashboard/backend/routers/data_sync.py.
_letzter_trigger: dict = {"quelle": None, "gestartet_am": None, "status": None, "meldung": None}


@router.get("")
def status():
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT kind AS quelle, MAX(fetched_at) AS letzter_abruf, COUNT(*) AS n_abrufe
            FROM kicker.raw_payload
            GROUP BY kind
            ORDER BY kind
            """
        ).fetchall()
        return {"quellen": [dict(r) for r in rows], "aktueller_lauf": _letzter_trigger}
    finally:
        conn.close()


@router.post("/trigger")
def trigger(quelle: str):
    if _letzter_trigger["status"] == "läuft":
        raise HTTPException(409, "Es läuft bereits ein Abruf.")
    _letzter_trigger.update(
        quelle=quelle,
        gestartet_am=datetime.now(timezone.utc).isoformat(),
        status="nicht_implementiert",
        meldung=(
            "Platzhalter: die Ingest-Pipeline ist ein separates Repo/Auftrag "
            "(PROJECT_CONTEXT.md Abschnitt 2). Dieser Endpoint zeigt nur das "
            "vorgesehene Trigger-/Status-Polling-Muster."
        ),
    )
    return _letzter_trigger
