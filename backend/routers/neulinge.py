"""Seite "Neulinge" -- Wie gut performen Neulinge in der Bundesliga?

Grundlage sind reale Saisonübergänge 2020-2025 (v_uebergaenge,
v_punkte_normiert in views.sql, Repo-Root), nicht nur die drei aktuellen
Aufsteiger -- die Frage "performen Neulinge gut" braucht Historie. Die
Web-Oberfläche ist auf Liga 1 eingeschränkt, deshalb liest diese Seite
ausschließlich Übergänge mit liga_nach = 1.

Drei Segmente, unabhängig voneinander (ein Spieler kann in mehreren stehen):
- mit_klub_aufgestiegen: beim Klub geblieben, der Klub ist aufgestiegen
- individuell_aufgestiegen: Vereinswechsel UND aus einer niedrigeren Liga
- wechsel_intern: Vereinswechsel innerhalb Liga 1

"Verblieben" (gleicher Verein, schon in Liga 1) ist nie ein Neuling-Segment,
dient aber als Vergleichsbasis (baseline_nach_position).
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Query

import db

router = APIRouter(prefix="/api/neulinge", tags=["neulinge"])

POSITIONS = ("GOALKEEPER", "DEFENDER", "MIDFIELDER", "FORWARD")
SEGMENTS = ("mit_klub_aufgestiegen", "individuell_aufgestiegen", "wechsel_intern")

_BASE_SQL = """
    SELECT u.player_id, u.season_id_von, u.season_id_nach, u.liga_von,
           u.team_id_von, tv.name AS team_name_von,
           u.team_id_nach, tn.name AS team_name_nach,
           u.position, u.punkte_von, u.punkte_nach, u.marktwert_nach,
           u.gleicher_verein, u.aufgestiegen,
           es.einsatzquote AS einsatzquote_nach,
           COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name
    FROM v_uebergaenge u
    JOIN kicker.player p ON p.player_id = u.player_id
    LEFT JOIN kicker.team tv ON tv.team_id = u.team_id_von
    LEFT JOIN kicker.team tn ON tn.team_id = u.team_id_nach
    LEFT JOIN v_einsatzsicherheit es ON es.player_id = u.player_id AND es.season_id = u.season_id_nach
    WHERE u.liga_nach = 1
      AND u.position IN ('GOALKEEPER','DEFENDER','MIDFIELDER','FORWARD')
      AND NOT (u.gleicher_verein = 1 AND u.liga_von = 1)
"""


def _segmentieren(row: dict) -> dict:
    row["mit_klub_aufgestiegen"] = bool(row["gleicher_verein"] and row["aufgestiegen"])
    row["individuell_aufgestiegen"] = bool(not row["gleicher_verein"] and row["liga_von"] > 1)
    row["wechsel_intern"] = bool(not row["gleicher_verein"] and row["liga_von"] == 1)
    if row["punkte_von"]:
        row["veraenderung_pct"] = (row["punkte_nach"] - row["punkte_von"]) / abs(row["punkte_von"])
    else:
        row["veraenderung_pct"] = None
    return row


def _load(conn: sqlite3.Connection, position: list[str] | None) -> list[dict]:
    sql = _BASE_SQL
    params: list = []
    if position:
        placeholders = ",".join("?" * len(position))
        sql += f" AND u.position IN ({placeholders})"
        params += position
    return [_segmentieren(dict(r)) for r in conn.execute(sql, params).fetchall()]


def _gefiltert(rows: list[dict], segmente: list[str] | None) -> list[dict]:
    aktive = segmente or list(SEGMENTS)
    return [r for r in rows if any(r[s] for s in aktive if s in SEGMENTS)]


@router.get("")
def liste(segment: list[str] | None = Query(None), position: list[str] | None = Query(None)):
    conn = db.get_connection()
    try:
        alle = _load(conn, position)
        gefiltert = _gefiltert(alle, segment)

        baseline_rows = conn.execute(
            """
            SELECT position, AVG(punkte_nach) AS avg_punkte
            FROM v_uebergaenge
            WHERE liga_nach = 1 AND gleicher_verein = 1 AND liga_von = 1
              AND position IN ('GOALKEEPER','DEFENDER','MIDFIELDER','FORWARD')
            GROUP BY position
            """
        ).fetchall()
        baseline = {r["position"]: r["avg_punkte"] for r in baseline_rows}

        return {"n": len(gefiltert), "baseline_nach_position": baseline, "uebergaenge": gefiltert}
    finally:
        conn.close()


@router.get("/kennzahlen")
def kennzahlen():
    conn = db.get_connection()
    try:
        alle = _load(conn, None)
        neulinge = _gefiltert(alle, None)
        n = len(neulinge)
        if n == 0:
            return {"neulinge": 0, "avg_punkte_normiert": None, "avg_veraenderung_pct": None, "anteil_stammplatz": None}

        avg_punkte = sum(r["punkte_nach"] for r in neulinge) / n
        veraenderungen = [r["veraenderung_pct"] for r in neulinge if r["veraenderung_pct"] is not None]
        avg_veraenderung = sum(veraenderungen) / len(veraenderungen) if veraenderungen else None
        mit_quote = [r for r in neulinge if r["einsatzquote_nach"] is not None]
        stammplatz = sum(1 for r in mit_quote if r["einsatzquote_nach"] >= 0.6) / len(mit_quote) if mit_quote else None

        return {
            "neulinge": n,
            "avg_punkte_normiert": avg_punkte,
            "avg_veraenderung_pct": avg_veraenderung,
            "anteil_stammplatz": stammplatz,
        }
    finally:
        conn.close()


@router.get("/zielverein-ranking")
def zielverein_ranking():
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT u.team_id_nach AS team_id, tn.name, COUNT(*) AS n, AVG(u.punkte_nach) AS avg_punkte_nach
            FROM v_uebergaenge u
            LEFT JOIN kicker.team tn ON tn.team_id = u.team_id_nach
            WHERE u.liga_nach = 1
              AND u.position IN ('GOALKEEPER','DEFENDER','MIDFIELDER','FORWARD')
              AND NOT (u.gleicher_verein = 1 AND u.liga_von = 1)
            GROUP BY u.team_id_nach
            HAVING COUNT(*) >= 3
            ORDER BY avg_punkte_nach DESC
            """
        ).fetchall()
        return {"ranking": [dict(r) for r in rows]}
    finally:
        conn.close()
