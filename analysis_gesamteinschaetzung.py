#!/usr/bin/env python3
"""Gesamteinschätzung 2026/27 -- führt drei bereits vorhandene Modelle plus
eine websuche-gestützte Handeinschätzung zu EINER Punkteausbeute-Zahl
zusammen:

- `model_points_prediction` (analysis_points_forecast.py): Basis-
  Punkteprognose aus kicker-Historie, leak-frei + Top-Spieler-Blend.
- `model_note_bias` (analysis_note_bias.py): wie stark understat-
  (Angriff/Mittelfeld/Abwehr) bzw. LigaInsider-Prozessdaten (Abwehr/Torwart)
  eine andere Note vorhersagen als die tatsächlich vergebene -- ein
  Residuum in Note-Einheiten (kicker-Rohskala grade = Note*100, siehe
  `punkte_je_residuum()`), hier über die kicker-Punkteformel
  (3,5-Note)*4 in einen Punkte-pro-Spiel-Zuschlag umgerechnet und mit der
  erwarteten Zahl an Einsätzen multipliziert. Domain-Gewicht orientiert
  sich am eigenen R^2 des jeweiligen Note-Bias-Modells (Torwart/Angriff
  vertrauenswürdiger als Abwehr, R^2 nur ~0,07 dort, siehe
  analysis_note_bias.py) -- sonst würde ein schwaches, verrauschtes
  Abwehr-Signal genauso stark einfließen wie ein saubereres.
- `model_einsatzzeit_prediction` (analysis_einsatzzeit.py): erwartete
  Einsatzquote, doppelt verwendet -- als Multiplikator für die
  Note-Korrektur UND als eigenständiger einsatzsicherheit_score.
- `annotation` (schluessel='talent'): websuche-gestützte Handeinschätzung
  je Spieler (analysis_websuche_annotieren.py schreibt hierhin), als
  kategorialer Zu-/Abschlag über QUALITATIV_DELTA (siehe unten) --
  bewusst kategorial statt einer von der Websuche selbst geschätzten
  Punktzahl, weil Freitext-Einschätzungen aus Presseartikeln keine
  kalibrierte Zahl hergeben, wohl aber eine grobe Richtung/Kategorie.

Schreibt CSV + planner.db (model_gesamteinschaetzung). Batch-Job, nach
jedem der drei Basismodelle und nach jeder Annotations-Runde neu
ausführen:
    python3 analysis_gesamteinschaetzung.py
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import db

EXPORTS_DIR = Path(__file__).parent / "exports"
SEASON_ID = "se-k00012026"
MATCHDAYS = 34

# Kategorie (annotation.wert bei schluessel='talent') -> Punkte-Zu-/Abschlag
# über die ganze Saison. Konservativ gehalten -- die Websuche liefert eine
# Richtung, keine kalibrierte Zahl, siehe Moduldocstring.
QUALITATIV_DELTA = {
    "gesetzt": 5.0,          # bestätigter Stammplatz, kleine Sicherheits-Bestätigung
    "rotation": -15.0,       # Konkurrenzkampf / Rotationsrisiko laut Vorschau
    "neuzugang_unklar": -10.0,   # neu, Rolle noch nicht etabliert
    "abgeschlagen": -40.0,   # explizit als Ersatzbank/Reservist eingeordnet
    "verletzt_laengerfristig": -60.0,
    "aufwaerts": 15.0,       # explizit als aufsteigende Formkurve/Wunschspieler beschrieben
}


def punkte_je_residuum(residual: float) -> float:
    """Kicker-Punkteformel (3,5-Note)*4, Note = grade/100 (siehe
    schema-Recherche: pm.grade liegt roh als Note*100 vor, 100=Note 1,0,
    600=Note 6,0). d(Punkte)/d(grade) = -4/100 = -0.04. model_note_bias.residual
    ist in genau dieser rohen, vorzeichengedrehten grade-Einheit (siehe
    analysis_note_bias.py: y=-grade) -- ein positives Residuum (Prozess
    sagt bessere Note voraus als vergeben, 'unterbewertet') übersetzt sich
    linear in einen positiven Punkte-Zuschlag pro Spiel."""
    return 0.04 * residual


def domain_gewicht(model_r2: float | None) -> float:
    """R^2-proportionales Vertrauen in die jeweilige Note-Bias-Domain,
    gedeckelt bei 0.6 -- ein R^2 von 1.0 würde sonst implizieren, dass der
    volle Note-Bias 1:1 in Punkte übersetzt wird, was angesichts der
    ohnehin schon groben Punkteformel-Rückrechnung zu aggressiv wäre."""
    if model_r2 is None or pd.isna(model_r2) or model_r2 <= 0:
        return 0.0
    return float(np.clip(model_r2 * 2.0, 0.0, 0.6))


def load_note_korrektur(conn) -> pd.DataFrame:
    nb = pd.read_sql_query(
        "SELECT player_id, domain, residual, model_r2 FROM model_note_bias WHERE season_id = ?",
        conn, params=(SEASON_ID,),
    )
    if nb.empty:
        return pd.DataFrame(columns=["player_id", "punkte_pro_spiel_korrektur"])
    nb["gewicht"] = nb["model_r2"].apply(domain_gewicht)
    nb["punkte_pro_spiel"] = nb["residual"].apply(punkte_je_residuum) * nb["gewicht"]

    # 'spielebene' ERSETZT die älteren Domains, statt zu ihnen addiert zu
    # werden. Sie misst dasselbe (Note gegen Prozessdaten), nur auf
    # Spielebene und mit offensiven UND defensiven Merkmalen in einem
    # Modell -- die Residuen überlappen sich also inhaltlich vollständig.
    # Würden sie summiert, bekäme jeder Spieler mit Spieltagsdaten seinen
    # Note-Bias doppelt angerechnet. Für Spieler ohne Spieltagsdaten (keine
    # LigaInsider-Verknüpfung oder zu wenige Spiele) bleiben die alten
    # Domains die einzige Quelle, deshalb werden sie nicht gelöscht.
    hat_spielebene = set(nb.loc[nb["domain"] == "spielebene", "player_id"])
    nb = nb[(nb["domain"] == "spielebene") | (~nb["player_id"].isin(hat_spielebene))]

    # Ein Abwehrspieler ohne Spieltagsdaten hat weiterhin zwei alte
    # Domain-Zeilen (angriff_mittelfeld + abwehr) -- dort bleibt es bei der
    # Summe, weil die beiden verschiedene Aspekte messen.
    agg = nb.groupby("player_id")["punkte_pro_spiel"].sum().reset_index()
    agg = agg.rename(columns={"punkte_pro_spiel": "punkte_pro_spiel_korrektur"})
    return agg


def load_qualitativ(conn) -> pd.DataFrame:
    ann = pd.read_sql_query(
        """
        SELECT entity_id AS player_id, wert, notiz, quelle, konfidenz
        FROM annotation
        WHERE entity_typ = 'player' AND schluessel = 'talent' AND gueltig_bis IS NULL
        """,
        conn,
    )
    if ann.empty:
        return pd.DataFrame(columns=["player_id", "punkte_qualitativ_delta", "qualitativ_begruendung"])
    # Konfidenz skaliert den Ausschlag -- eine Einschätzung mit konfidenz=50
    # (z.B. "koennte" / einzelne, schwache Quelle) darf nicht denselben
    # Effekt haben wie eine mit konfidenz=85 (mehrere unabhängige Quellen,
    # reale Aufstellungsdaten). Vorher wurde konfidenz gar nicht genutzt --
    # an Brown/Karetsas gefunden: eine vorsichtige erste Einschätzung
    # (konfidenz=55-65) wirkte genauso stark wie eine später bestätigte
    # (konfidenz=85, echtes Startelf-Tor).
    ann["delta"] = ann["wert"].map(QUALITATIV_DELTA).fillna(0.0) * (ann["konfidenz"].fillna(50) / 100.0)
    # Mehrere Annotationen je Spieler moeglich (verschiedene Quellen) --
    # Deltas summieren, Begruendungen zu einem Text zusammenfassen.
    grouped = ann.groupby("player_id").agg(
        punkte_qualitativ_delta=("delta", "sum"),
        qualitativ_begruendung=("notiz", lambda s: " | ".join(x for x in s if x)),
    ).reset_index()
    return grouped


def main() -> None:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.get_connection()

    basis = pd.read_sql_query(
        "SELECT player_id, predicted_points FROM model_points_prediction WHERE season_id = ?",
        conn, params=(SEASON_ID,),
    )
    einsatz = pd.read_sql_query(
        "SELECT player_id, erwartete_einsatzquote, einsatzsicherheit_score FROM model_einsatzzeit_prediction WHERE season_id = ?",
        conn, params=(SEASON_ID,),
    )
    note_korrektur = load_note_korrektur(conn)
    qualitativ = load_qualitativ(conn)

    out = basis.merge(einsatz, on="player_id", how="left")
    out = out.merge(note_korrektur, on="player_id", how="left")
    out = out.merge(qualitativ, on="player_id", how="left")

    out["punkte_pro_spiel_korrektur"] = out["punkte_pro_spiel_korrektur"].fillna(0.0)
    out["erwartete_spiele"] = (out["erwartete_einsatzquote"].fillna(0.0) * MATCHDAYS)
    out["punkte_notekorrektur"] = out["punkte_pro_spiel_korrektur"] * out["erwartete_spiele"]
    out["punkte_qualitativ_delta"] = out["punkte_qualitativ_delta"].fillna(0.0)

    # Ligaabgang (annotation 'einsatzverein' = 'KEINER'): der Spieler bleibt
    # nach Regel 3.6 im Kader, kann aber nicht mehr punkten. Das ist kein
    # Zu-/Abschlag, sondern eine harte Null -- ein Abschlag aus
    # QUALITATIV_DELTA würde bei einem 108-Punkte-Spieler wie Zetterer
    # (Wechsel nach Leeds) nur einen Teil wegnehmen und ihn weiter als
    # kaufenswert ausweisen.
    abgang = pd.read_sql_query(
        """
        SELECT entity_id AS player_id FROM annotation
        WHERE entity_typ = 'player' AND schluessel = 'einsatzverein'
          AND wert = 'KEINER' AND gueltig_bis IS NULL
        """,
        conn,
    )["player_id"].tolist()
    if abgang:
        maske = out["player_id"].isin(abgang)
        out.loc[maske, ["punkte_notekorrektur", "punkte_qualitativ_delta"]] = 0.0
        out.loc[maske, "predicted_points"] = 0.0
        print(f"Ligaabgang (einsatzverein='KEINER'): {int(maske.sum())} Spieler auf 0 Punkte gesetzt")
    # Bei sehr schwacher Basisprognose (Ersatzbank-Spieler) kann ein
    # kategorialer Abschlag (z.B. 'rotation' bei El Mala, -15) die Summe
    # unter 0 druecken -- eine negative Saison-Punktzahl ist im
    # kicker-Punktesystem nicht sinnvoll, deshalb bei 0 gekappt.
    out["punkteausbeute_final"] = np.maximum(
        out["predicted_points"].fillna(0.0) + out["punkte_notekorrektur"] + out["punkte_qualitativ_delta"],
        0.0,
    )

    names = pd.read_sql_query(
        "SELECT player_id, COALESCE(display_long_name, first_name || ' ' || last_name, display_name) AS name FROM kicker.player",
        conn,
    )
    export = out.merge(names, on="player_id", how="left").sort_values("punkteausbeute_final", ascending=False)
    export.to_csv(EXPORTS_DIR / "gesamteinschaetzung_2026_liga1.csv", index=False)

    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (
            r["player_id"], SEASON_ID,
            float(r["predicted_points"]) if pd.notna(r["predicted_points"]) else None,
            float(r["punkte_notekorrektur"]) if pd.notna(r["punkte_notekorrektur"]) else 0.0,
            float(r["punkte_qualitativ_delta"]) if pd.notna(r["punkte_qualitativ_delta"]) else 0.0,
            float(r["punkteausbeute_final"]) if pd.notna(r["punkteausbeute_final"]) else None,
            float(r["einsatzsicherheit_score"]) if pd.notna(r.get("einsatzsicherheit_score")) else None,
            r.get("qualitativ_begruendung") if pd.notna(r.get("qualitativ_begruendung")) else None,
            now,
        )
        for _, r in out.iterrows()
    ]
    conn.executemany(
        """
        INSERT INTO model_gesamteinschaetzung
            (player_id, season_id, punkte_basis, punkte_notekorrektur, punkte_qualitativ_delta,
             punkteausbeute_final, einsatzsicherheit_score, qualitativ_begruendung, computed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (player_id, season_id) DO UPDATE SET
            punkte_basis = excluded.punkte_basis,
            punkte_notekorrektur = excluded.punkte_notekorrektur,
            punkte_qualitativ_delta = excluded.punkte_qualitativ_delta,
            punkteausbeute_final = excluded.punkteausbeute_final,
            einsatzsicherheit_score = excluded.einsatzsicherheit_score,
            qualitativ_begruendung = excluded.qualitativ_begruendung,
            computed_at = excluded.computed_at
        """,
        rows,
    )
    conn.commit()
    print(f"{len(rows)} Zeilen nach model_gesamteinschaetzung (planner.db) geschrieben.")
    print(f"-> exports/gesamteinschaetzung_2026_liga1.csv")
    print(f"\nmit Note-Korrektur ungleich 0: {(out['punkte_notekorrektur'].abs() > 0.01).sum()}")
    print(f"mit qualitativer Annotation: {(out['punkte_qualitativ_delta'].abs() > 0.01).sum()}")
    conn.close()


if __name__ == "__main__":
    main()
