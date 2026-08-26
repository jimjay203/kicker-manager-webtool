"""Datenpflege -- Kann ich den Zahlen trauen? Letzter Abruf je Quelle,
Regelprüfung (Punktesystem-Konstanten je Saison), Modellgüte
(Preisresiduen/Punkteprognose), Trigger als Hintergrundtask.

kicker.db wird von diesem Webtool selbst aktualisiert (kicker_ingest.py,
portiert aus dem separaten kicker-manager-Repo, siehe PROJECT_CONTEXT.md
Abschnitt 2) -- ihr Quellen-Status kommt weiterhin aus kicker.raw_payload.
understat wird von understat_mirror.py/understat_ingest.py aus diesem Repo
heraus befüllt (siehe db.py), hat aber keine eigene raw_payload-Tabelle (die
Spiel-JSONs sind lokale Dateien, kein HTTP-Abruf) und deshalb auch keinen
eigenen Trigger hier. LigaInsider -- sowohl die Verletzten-/Gesperrten-
Pipeline (ligainsider_scraper.py/ligainsider_extract.py) als auch die
Ranking-Pipeline (ligainsider_ranking_scraper.py/_ingest.py, 22
Kategorien, ~5 Min. Laufzeit) -- läuft über den Trigger-Endpoint; ihr
Rohpayload liegt in ligainsider.raw_payload (eigene Tabelle, siehe
schema_ligainsider.sql), da kicker.db read-only angehängt ist.
ligainsider_confirm.py (Zuordnung Meldung -> pl-k...) bleibt bewusst
CLI-only -- die Zuordnungsprüfung braucht ein Auge, keinen Klick.

Vor jedem kicker- bzw. LigaInsider-Sammeln-Lauf läuft ein Backup der
jeweiligen DB-Datei (kicker_ingest_safety.backup_db(), siehe dort) sowie --
nur bei kicker -- eine Plausibilitätsprüfung, die den erwarteten
Vorsaison-Spiegel-Umbruch von einem kaputten Abruf unterscheidet
(kicker_ingest_safety.check_season_plausibility()).
"""
from __future__ import annotations

import io
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from fastapi import APIRouter, HTTPException

import db
import kicker_ingest
import kicker_ingest_safety
import ligainsider_extract
import ligainsider_ranking_ingest
import ligainsider_ranking_scraper
import ligainsider_scraper

router = APIRouter(prefix="/api/ingest-status", tags=["ingest-status"])

# In-Prozess-Status des zuletzt angestoßenen Laufs -- bewusst kein
# Dauerprozess und keine eigene DB-Tabelle dafür (anders als z. B.
# Annotationen): der Zustand ist flüchtig und muss einen Prozess-Neustart
# nicht überleben, siehe Muster in health-dashboard/backend/routers/data_sync.py.
_letzter_trigger: dict = {"quelle": None, "gestartet_am": None, "status": None, "meldung": None}


def _aktuelle_kicker_saison() -> int:
    """kicker-Saisonjahr (Startjahr, z. B. 2026 für 2026/27) aus dem
    aktuellen Datum -- Saisonwechsel liegt im Sommer, nicht am 1. Januar."""
    now = datetime.now(timezone.utc)
    return now.year if now.month >= 7 else now.year - 1


def _capture_log(logger_name: str) -> tuple[logging.Handler, io.StringIO]:
    """Fängt Log-Ausgaben eines Moduls (z. B. Fehler-/Blockade-Meldungen aus
    kicker_ingest.run(), das Exceptions selbst abfängt statt sie zu werfen)
    im Klartext auf, um sie als `meldung` im Trigger-Status zeigen zu können."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logging.getLogger(logger_name).addHandler(handler)
    return handler, stream


def _kicker_aktualisieren() -> str:
    db_path = Path(kicker_ingest.DEFAULT_DB_PATH)
    kicker_ingest_safety.backup_db(db_path, db_path.parent / "backups")

    saison = _aktuelle_kicker_saison()
    args = SimpleNamespace(
        liga=None, saison=saison, matchday=None,
        db=str(db_path), sources=kicker_ingest.DEFAULT_SOURCES_TOML,
        force_refetch=False, force=False, no_backup=True,
        dry_run=False, skip_seasons=False, skip_rounds=False,
    )
    handler, stream = _capture_log("ingest")
    try:
        exit_code = kicker_ingest.run(args)
    finally:
        logging.getLogger("ingest").removeHandler(handler)

    if exit_code != 0:
        raise RuntimeError(
            stream.getvalue().strip() or "kicker-Aktualisierung mit Fehlern beendet (siehe Server-Log)."
        )
    return f"kicker aktualisiert (Liga 1-3, Saison {saison})."


def _ligainsider_sammeln() -> str:
    ligainsider_path = Path(db.LIGAINSIDER_DB_PATH)
    kicker_ingest_safety.backup_db(ligainsider_path, ligainsider_path.parent / "backups")
    ligainsider_scraper.run()
    return "LigaInsider gesammelt (Liga 1)."


def _ligainsider_extrahieren() -> str:
    ligainsider_extract.run()
    return "LigaInsider extrahiert (Liga 1)."


def _ligainsider_ranking_aktualisieren() -> str:
    ligainsider_path = Path(db.LIGAINSIDER_DB_PATH)
    kicker_ingest_safety.backup_db(ligainsider_path, ligainsider_path.parent / "backups")
    ligainsider_ranking_scraper.run()
    n_seiten, n_zeilen, n_matched = ligainsider_ranking_ingest.run()
    return f"LigaInsider-Ranking aktualisiert: {n_seiten} Seiten, {n_zeilen} Metrik-Zeilen, {n_matched} neu verknüpft."


AKTIONEN: dict[str, Callable[[], str]] = {
    "kicker": _kicker_aktualisieren,
    "ligainsider_sammeln": _ligainsider_sammeln,
    "ligainsider_extrahieren": _ligainsider_extrahieren,
    "ligainsider_ranking": _ligainsider_ranking_aktualisieren,
}


def _run_and_report(aktion: Callable[[], str]) -> None:
    try:
        meldung = aktion()
        _letzter_trigger.update(status="fertig", meldung=meldung)
    except Exception as exc:
        _letzter_trigger.update(status="fehler", meldung=str(exc))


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
    if quelle not in AKTIONEN:
        raise HTTPException(404, f"Unbekannte Aktion: {quelle}")
    if _letzter_trigger["status"] == "läuft":
        raise HTTPException(409, "Es läuft bereits ein Abruf.")
    _letzter_trigger.update(
        quelle=quelle,
        gestartet_am=datetime.now(timezone.utc).isoformat(),
        status="läuft",
        meldung=None,
    )
    threading.Thread(target=_run_and_report, args=(AKTIONEN[quelle],), daemon=True).start()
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
