#!/usr/bin/env python3
"""Schreibhilfe für websuche-gestützte Talent-Annotationen (annotation,
schluessel='talent', schema_planner.sql). Kein Batch-Job mit eigenem
main() wie die analysis_*.py-Skripte -- wird aus einer interaktiven Runde
heraus importiert (analysis_websuche_annotieren.py sammelt die Aufrufe),
weil die Einschätzungen aus Websuche-Ergebnissen kommen, die sich nicht
deterministisch aus der Datenbank ableiten lassen.

wert muss einer der QUALITATIV_DELTA-Schlüssel aus
analysis_gesamteinschaetzung.py sein, sonst zählt die Annotation dort mit
Delta 0 (kein Fehler, aber wirkungslos) -- deshalb hier zur Laufzeit
geprüft.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import db
from analysis_gesamteinschaetzung import QUALITATIV_DELTA

HEUTE = date.today().isoformat()


def find_player(conn, name_like: str, team_like: str | None = None) -> list[dict]:
    """Sucht Spieler in der Liga-1-2026-Zielsaison über Namensteilstring,
    optional zusätzlich über Vereinsnamen eingeschränkt -- Vorstufe zu
    annotate(), damit man vor dem Schreiben die player_id verifiziert statt
    blind auf einen Namenstreffer zu vertrauen (Vor-/Nachname-Kollisionen
    sind in kicker.player nicht selten, siehe El-Mala-Fall in dieser
    Session)."""
    q = """
        SELECT p.player_id, p.first_name, p.last_name, t.name AS team, ps.position, ps.market_value
        FROM kicker.player p
        JOIN kicker.player_season ps ON ps.player_id = p.player_id AND ps.season_id = 'se-k00012026'
        LEFT JOIN kicker.team t ON t.team_id = ps.team_id
        WHERE (p.last_name LIKE ? OR p.first_name LIKE ? OR p.display_long_name LIKE ?)
    """
    params = [f"%{name_like}%"] * 3
    if team_like:
        q += " AND t.name LIKE ?"
        params.append(f"%{team_like}%")
    rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


def annotate(player_id: str, wert: str, notiz: str, quelle: str, konfidenz: int) -> None:
    if wert not in QUALITATIV_DELTA:
        raise ValueError(f"Unbekannter wert '{wert}', erlaubt: {sorted(QUALITATIV_DELTA)}")
    conn = db.get_connection()
    now = datetime.now(timezone.utc).isoformat()
    # Upsert über den Teil-Unique-Index annotation_aktuell (entity_typ,
    # entity_id, schluessel WHERE gueltig_bis IS NULL) -- vorherige
    # 'aktuelle' Talent-Annotation desselben Spielers wird geschlossen
    # (gueltig_bis gesetzt), nicht überschrieben, damit die Historie
    # nachvollziehbar bleibt (wie die annotation-Tabelle es vorsieht).
    conn.execute(
        """
        UPDATE annotation SET gueltig_bis = ?
        WHERE entity_typ = 'player' AND entity_id = ? AND schluessel = 'talent' AND gueltig_bis IS NULL
        """,
        (HEUTE, player_id),
    )
    conn.execute(
        """
        INSERT INTO annotation (entity_typ, entity_id, schluessel, wert, konfidenz, gueltig_ab, quelle, notiz, erfasst_am)
        VALUES ('player', ?, 'talent', ?, ?, ?, ?, ?, ?)
        """,
        (player_id, wert, konfidenz, HEUTE, quelle, notiz, now),
    )
    conn.commit()
    conn.close()
