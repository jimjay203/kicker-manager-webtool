#!/usr/bin/env python3
"""Handeingaben aus planner.db als versionierbare CSVs sichern und
zurückspielen.

Warum das nötig ist: `data/*.db` ist gitignoriert (siehe .gitignore) -- richtig
für kicker.db, understat.db und ligainsider.db, die alle aus einer Pipeline
reproduzierbar sind. Für planner.db ist es aber gefährlich: dort liegen genau
die Daten, die NICHT reproduzierbar sind, weil sie aus Recherche und
Nutzerentscheidungen stammen (PROJECT_CONTEXT.md Abschnitt 6: "Handeingaben
landen nie in den Ingest-Tabellen, und der Ingest überschreibt sie nie").
Konkret: 581 historisierte `talent`-Annotationen mit Quelle und Begründung,
die Einsatzverein-Korrekturen für Leihen und Ligaabgänge, und die 14
recherchierten `kaderregel`-Einträge inklusive der beiden widerlegten Mythen.
Ginge planner.db verloren, wäre das mehrtägige Recherchearbeit -- und ohne die
Annotationen fallen Torhüter und Aufsteiger in der Punkteprognose auf den
falschen Modellpfad zurück (9.7).

Modelltabellen (`model_*`, `kader_kandidat`, `torwart_trio`) werden bewusst
NICHT exportiert: die entstehen in Sekunden neu aus den Batchläufen und wären
nur Diff-Rauschen.

    python3 planner_handeingaben.py export    # planner.db -> handeingaben/*.csv
    python3 planner_handeingaben.py import    # handeingaben/*.csv -> planner.db
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import db

ZIEL = Path(__file__).parent / "handeingaben"
# Tabelle -> Spalten, die eine Zeile eindeutig machen (für den Import-Abgleich).
# `id` ist bewusst nicht dabei: Autoincrement-Werte sind zwischen zwei
# Rechnern verschieden und würden bei jedem Export den Diff aufblähen.
TABELLEN: dict[str, tuple[str, ...]] = {
    "annotation": ("entity_typ", "entity_id", "schluessel", "gueltig_ab"),
    "kaderregel": ("thema",),
    "szenario": ("name", "season_id"),
    "termin": ("team_id", "wettbewerb", "runde", "datum_von"),
}


def spalten(conn, tabelle: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({tabelle})") if r[1] != "id"]


def exportiere() -> None:
    conn = db.get_connection()
    ZIEL.mkdir(exist_ok=True)
    for tabelle, schluessel in TABELLEN.items():
        cols = spalten(conn, tabelle)
        if not cols:
            print(f"  {tabelle}: existiert nicht, übersprungen")
            continue
        # Stabile Sortierung, damit der Diff zwischen zwei Exporten nur die
        # echten Änderungen zeigt und nicht die Zeilenreihenfolge.
        order = ", ".join(schluessel)
        rows = conn.execute(f"SELECT {', '.join(cols)} FROM {tabelle} ORDER BY {order}").fetchall()
        pfad = ZIEL / f"{tabelle}.csv"
        with pfad.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(cols)
            w.writerows([tuple(r) for r in rows])
        print(f"  {tabelle}: {len(rows)} Zeilen -> {pfad.relative_to(Path.cwd())}")
    conn.close()


def importiere() -> None:
    conn = db.get_connection()
    for tabelle, schluessel in TABELLEN.items():
        pfad = ZIEL / f"{tabelle}.csv"
        if not pfad.exists():
            print(f"  {tabelle}: keine CSV, übersprungen")
            continue
        with pfad.open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            zeilen = list(reader)
        cols = reader.fieldnames or []
        neu = 0
        for z in zeilen:
            # Nur einfügen, was noch nicht da ist -- der Import darf eine
            # laufende planner.db ergänzen, aber niemals neuere Handeingaben
            # überschreiben. Dieselbe Regel wie beim Ingest.
            wo = " AND ".join(f"{k} IS ?" for k in schluessel)
            da = conn.execute(
                f"SELECT 1 FROM {tabelle} WHERE {wo}", [z[k] or None for k in schluessel]
            ).fetchone()
            if da:
                continue
            conn.execute(
                f"INSERT INTO {tabelle} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                [z[c] if z[c] != "" else None for c in cols],
            )
            neu += 1
        print(f"  {tabelle}: {neu} von {len(zeilen)} Zeilen eingefügt "
              f"({len(zeilen) - neu} waren schon vorhanden)")
    conn.commit()
    conn.close()


def main() -> None:
    modus = sys.argv[1] if len(sys.argv) > 1 else ""
    if modus == "export":
        print("Handeingaben aus planner.db exportieren:")
        exportiere()
    elif modus == "import":
        print("Handeingaben nach planner.db einspielen:")
        importiere()
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
