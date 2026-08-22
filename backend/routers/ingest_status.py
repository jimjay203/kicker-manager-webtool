"""Datenpflege -- Kann ich den Zahlen trauen? Letzter Abruf je Quelle,
Regelprüfung (Punktesystem-Konstanten je Saison), Modellgüte
(Preisresiduen/Punkteprognose), Trigger als Hintergrundtask.

kicker ist nicht Teil dieses Auftrags -- die Pipeline lebt in einem
separaten Repo (siehe PROJECT_CONTEXT.md Abschnitt 2), ihr Quellen-Status
kommt aus kicker.raw_payload. understat wird von understat_mirror.py/
understat_ingest.py aus diesem Repo heraus befüllt (siehe db.py), hat aber
keine eigene raw_payload-Tabelle (die Spiel-JSONs sind lokale Dateien, kein
HTTP-Abruf). LigaInsider ruft dieses Webtool selbst ab
(ligainsider_scraper.py/ligainsider_extract.py, CLI-Skripte im Repo-Root,
nicht über die API getriggert -- wie in kicker-manager auch); ihr
Rohpayload liegt in ligainsider.raw_payload (eigene Tabelle, siehe
schema_ligainsider.sql), da kicker.db read-only angehängt ist. Der
generische Trigger-Endpoint bleibt für kicker/understat ein Platzhalter
(Status-Polling-Muster, kein Dauerprozess).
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
            FROM (
                SELECT kind, fetched_at FROM kicker.raw_payload
                UNION ALL
                SELECT kind, fetched_at FROM ligainsider.raw_payload
            )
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


@router.get("/regelpruefung")
def regelpruefung():
    """Punktesystem-Konstanten je Saison und Liga -- die historisch belegten
    Brüche (Startelf-Bonus 2020 nur +2, Assist-Bonus bis 2023 nur +1, siehe
    PROJECT_CONTEXT.md 3.3) sind erwartet, keine Regelverstöße."""
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT s.liga, s.jahr,
                   GROUP_CONCAT(DISTINCT pm.pts_starter) AS starter_bonus,
                   GROUP_CONCAT(DISTINCT pm.pts_assists / NULLIF(pm.assists, 0)) AS assist_bonus
            FROM kicker.player_match pm
            JOIN kicker.match m ON m.match_id = pm.match_id
            JOIN kicker.season s ON s.season_id = m.season_id
            GROUP BY s.liga, s.jahr ORDER BY s.liga, s.jahr
            """
        ).fetchall()
        verstoesse = conn.execute(
            """
            SELECT s.liga, s.jahr, COUNT(*) AS n
            FROM kicker.player_match pm
            JOIN kicker.match m ON m.match_id = pm.match_id
            JOIN kicker.season s ON s.season_id = m.season_id
            WHERE pm.grade IS NOT NULL AND pm.pts_grade <> (350 - pm.grade) * 4 / 100
            GROUP BY s.liga, s.jahr ORDER BY s.liga, s.jahr
            """
        ).fetchall()
        return {
            "konstanten_je_saison": [dict(r) for r in rows],
            "notenformel_verstoesse": [dict(r) for r in verstoesse],
        }
    finally:
        conn.close()


@router.get("/modellguete")
def modellguete():
    conn = db.get_connection()
    try:
        preis = conn.execute(
            "SELECT season_id, model_r2, computed_at, COUNT(*) AS n FROM model_price_prediction GROUP BY season_id, model_r2, computed_at"
        ).fetchall()
        punkte = conn.execute(
            "SELECT season_id, model_r2, computed_at, COUNT(*) AS n FROM model_points_prediction GROUP BY season_id, model_r2, computed_at"
        ).fetchall()
        return {"preismodell": [dict(r) for r in preis], "punktemodell": [dict(r) for r in punkte]}
    finally:
        conn.close()
