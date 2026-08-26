#!/usr/bin/env python3
"""Einsatzzeit-Prognose 2026/27.

Ziel: erwartete Startelf-/Einsatzquote der Saison N+1 aus der Vorsaison,
nach demselben Prinzip wie analysis_points_forecast.py (kein Blick in die
Zukunft, Regression auf historischen Übergängen, angewandt auf 2025->2026).
Zwei Teile:

1. **Basismodell (alle Ligen, nur kicker-Daten).** Logit-Regression:
   logit(Einsatzquote_Ziel) ~ logit(Startelf-Quote_Vorsaison) +
   logit(Einsatzquote_Vorsaison) + Alter + Alter^2 + log(Marktwert) +
   Vereinswechsel + aufgestiegen/abgestiegen + Position. Trainiert auf allen
   historischen Übergängen, Spiegel-Leak (siehe analysis_points_forecast.py
   Moduldocstring Punkt 1) mit derselben `find_unplayed_seasons()`-Funktion
   herausgefiltert -- sonst hätte das Modell für den Übergang 2025->2026
   wieder "Ziel = Vorsaison" gelernt.
2. **Prozess-Korrektur (nur Liga 1, wo understat/LigaInsider vorliegen).**
   Die reine Kennzahlen-Fortschreibung sieht nicht, ob ein Spieler zwischen
   mehreren Positionen rotiert wurde (Rotations-/Utility-Rolle, unsicherer
   als ein fester Stammplatz -- am echten Fall Anton Kade in dieser Session
   beobachtet: understat führte ihn 2025 in vier verschiedenen
   Positionsgruppen). `einsatzsicherheit_score` (0-100) kombiniert die
   Modellquote mit einem Abschlag für Positionsstreuung
   (understat_player_match, >=3 verschiedene Positionsgruppen) und einem
   kleinen Bestätigungsbonus, wenn LigaInsider unabhängig ähnlich viele
   Einsätze zählt wie kicker.

Liest kicker.db + understat.db + ligainsider.db (alle read-only bzw. wie in
db.py angehängt), schreibt CSV + planner.db (model_einsatzzeit_prediction).
Batch-Job, separat ausführen:
    python3 analysis_einsatzzeit.py
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import db
from analysis_price_residuals import POSITIONS
from analysis_points_forecast import age_at, find_unplayed_seasons

EXPORTS_DIR = Path(__file__).parent / "exports"
EPS = 1e-3  # Clipping-Rand für logit(), 0/1-Quoten sonst undefiniert
QUELLJAHR = 2025
ZIELJAHR = 2026


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def load_player_seasons(conn: sqlite3.Connection) -> pd.DataFrame:
    df = pd.read_sql_query(
        """
        SELECT ps.player_id, ps.season_id, s.liga, s.jahr, s.matchdays, ps.team_id,
               ps.position, ps.market_value, ps.starter, ps.joker, p.birthday
        FROM kicker.player_season ps
        JOIN kicker.season s ON s.season_id = ps.season_id
        JOIN kicker.player p ON p.player_id = ps.player_id
        WHERE ps.team_id IS NOT NULL
        """,
        conn,
    )
    # Erste Mannschaft vor Reserve, siehe analysis_price_residuals.load_player_seasons.
    df = df.sort_values("liga").drop_duplicates(subset=["player_id", "jahr"], keep="first")
    df["startelf_quote"] = df["starter"] / df["matchdays"]
    df["einsatzquote"] = (df["starter"].fillna(0) + df["joker"].fillna(0)) / df["matchdays"]
    return df


def build_transitions(df: pd.DataFrame) -> pd.DataFrame:
    src = df.copy()
    nxt = df[["player_id", "jahr", "liga", "position", "team_id", "startelf_quote", "einsatzquote"]].copy()
    nxt["jahr"] = nxt["jahr"] - 1
    nxt = nxt.rename(columns={
        "liga": "liga_next", "position": "position_next", "team_id": "team_id_next",
        "startelf_quote": "startelf_quote_target", "einsatzquote": "einsatzquote_target",
    })
    merged = src.merge(nxt, on=["player_id", "jahr"], how="inner")
    merged = merged.dropna(subset=["startelf_quote", "einsatzquote", "einsatzquote_target", "birthday"])
    merged["age_next"] = merged.apply(lambda r: age_at(r["birthday"], r["jahr"] + 1), axis=1)
    merged = merged.dropna(subset=["age_next"])
    merged["same_club"] = (merged["team_id"] == merged["team_id_next"]).astype(float)
    merged["aufgestiegen"] = (merged["liga"] > merged["liga_next"]).astype(float)
    merged["abgestiegen"] = (merged["liga"] < merged["liga_next"]).astype(float)
    return merged


FEATURE_NAMES = ["const", "logit_startelf_vor", "logit_einsatz_vor", "age", "age2",
                  "log_market_value", "same_club", "aufgestiegen", "abgestiegen",
                  "pos_DEF", "pos_MID", "pos_FOR"]


def make_features(sub: pd.DataFrame) -> np.ndarray:
    pos_dummies = pd.get_dummies(sub["position_next"]).reindex(columns=POSITIONS, fill_value=0)
    return np.column_stack([
        np.ones(len(sub)),
        logit(sub["startelf_quote"].to_numpy(dtype=float)),
        logit(sub["einsatzquote"].to_numpy(dtype=float)),
        sub["age_next"].to_numpy(dtype=float),
        sub["age_next"].to_numpy(dtype=float) ** 2,
        np.log(np.clip(sub["market_value"].to_numpy(dtype=float), 1, None)),
        sub["same_club"].to_numpy(dtype=float),
        sub["aufgestiegen"].to_numpy(dtype=float),
        sub["abgestiegen"].to_numpy(dtype=float),
        pos_dummies["DEFENDER"].to_numpy(dtype=float),
        pos_dummies["MIDFIELDER"].to_numpy(dtype=float),
        pos_dummies["FORWARD"].to_numpy(dtype=float),
    ])


def fit_einsatz_modell(transitions: pd.DataFrame, liga: int) -> dict:
    sub = transitions[transitions["liga_next"] == liga].copy()
    sub = sub[sub["position_next"].isin(POSITIONS)]
    sub = sub.dropna(subset=["market_value"])
    n = len(sub)
    if n < 30:
        return {"liga": liga, "n": n, "ok": False}
    X = make_features(sub)
    y = logit(sub["einsatzquote_target"].to_numpy(dtype=float))
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ coef
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return {"liga": liga, "n": n, "ok": True, "coef": coef, "r2": r2, "feature_names": FEATURE_NAMES}


def predict_einsatzquote(model: dict, row: pd.Series) -> float:
    x = np.array([
        1.0,
        logit(np.array([row["startelf_quote"]]))[0],
        logit(np.array([row["einsatzquote"]]))[0],
        row["age_next"], row["age_next"] ** 2,
        np.log(max(row["market_value"], 1)),
        1.0 if row["same_club"] else 0.0,
        1.0 if row["aufgestiegen"] else 0.0,
        1.0 if row["abgestiegen"] else 0.0,
        1.0 if row["position_next"] == "DEFENDER" else 0.0,
        1.0 if row["position_next"] == "MIDFIELDER" else 0.0,
        1.0 if row["position_next"] == "FORWARD" else 0.0,
    ])
    return float(sigmoid(x @ model["coef"]))


# --------------------------------------------------------------------------
# Prozess-Korrektur (nur Liga 1): Positionsstreuung (understat) +
# Bestätigung durch unabhängige Einsatzzahlen (LigaInsider).
# --------------------------------------------------------------------------

POSITIONSGRUPPE = {  # wie v_us_positionsarbitrage in views.sql, hier in Python
    "GK": "torwart",
}


def positionsgruppe(code: str) -> str | None:
    if code == "Sub":
        return None
    if code == "GK":
        return "torwart"
    if code.startswith("D"):
        return "abwehr"
    if code.startswith("F"):
        return "sturm"
    return "mittelfeld"  # M..., AMC/AMR/AML etc.


def load_understat_prozesssignale(conn: sqlite3.Connection, jahr: int) -> pd.DataFrame:
    """Je kicker-player_id: Minutenanteil und Anzahl unterschiedlicher
    Positionsgruppen in der Vorsaison (Liga 1, understat deckt nur die
    Bundesliga ab)."""
    rows = pd.read_sql_query(
        """
        SELECT xp.kicker_player_id AS player_id, upm.position, upm.minutes
        FROM understat.understat_player_match upm
        JOIN understat.understat_match um ON um.understat_match_id = upm.understat_match_id
        JOIN understat.xref_player xp ON xp.understat_player_id = upm.understat_player_id
        WHERE um.season = ? AND xp.kicker_player_id IS NOT NULL
        """,
        conn, params=(jahr,),
    )
    if rows.empty:
        return rows
    rows["gruppe"] = rows["position"].apply(positionsgruppe)
    minuten = rows.groupby("player_id")["minutes"].sum().rename("us_minuten")
    n_gruppen = rows.dropna(subset=["gruppe"]).groupby("player_id")["gruppe"].nunique().rename("us_n_positionsgruppen")
    out = pd.concat([minuten, n_gruppen], axis=1).reset_index()
    out["us_minutenanteil"] = out["us_minuten"] / (34 * 90.0)
    return out


def load_ligainsider_einsaetze(conn: sqlite3.Connection, jahr: int) -> pd.DataFrame:
    """Je kicker-player_id: höchste in irgendeiner Kategorie berichtete
    Einsatzzahl der Vorsaison (liga=1) -- jede Kategorie trägt dieselbe
    einsaetze-Spalte mit, MAX ist deshalb nur eine robuste Einzelwert-
    Extraktion, keine echte Aggregation über verschiedene Größen."""
    return pd.read_sql_query(
        """
        SELECT xp.player_id, MAX(r.einsaetze) AS li_einsaetze
        FROM ligainsider.ranking r
        JOIN ligainsider.xref_player xp ON xp.quelle = 'ligainsider' AND xp.externe_id = r.player_extern
        WHERE r.liga = 1 AND CAST(SUBSTR(r.saison, 1, 4) AS INTEGER) = ?
        GROUP BY xp.player_id
        """,
        conn, params=(jahr,),
    )


def einsatzsicherheit_score(modell_quote: float, us_n_positionsgruppen: float | None,
                             us_minutenanteil: float | None, kicker_einsatzquote_vor: float,
                             li_einsaetze: float | None) -> tuple[float, str]:
    """0-100, transparent additiv (kein Blackbox-Ensemble): Basis aus der
    Modellquote, Auf-/Abschläge aus den Prozess-Signalen. Begründung wird als
    Text mitgeliefert (welche Quellen tatsächlich beigetragen haben), damit
    das Ergebnis nachvollziehbar bleibt (Projektphilosophie, siehe
    analysis_note_bias.py/PROJECT_CONTEXT.md 4.1)."""
    score = modell_quote * 100.0
    quellen = ["kicker"]

    if us_n_positionsgruppen is not None:
        quellen.append("understat")
        if us_n_positionsgruppen >= 3:
            score -= 8.0  # Rotations-/Utility-Rolle, siehe Moduldocstring (Fall Kade)
        elif us_n_positionsgruppen == 1:
            score += 3.0  # feste Rolle, ein Positionscode über die ganze Saison

        if us_minutenanteil is not None:
            diff = us_minutenanteil - kicker_einsatzquote_vor
            if diff < -0.15:
                score -= 5.0  # understat sieht deutlich weniger Spielanteil als kicker vermeldet
            elif diff > 0.15:
                score += 3.0  # understat bestätigt hohe Spielzeit ueber die kicker-Quote hinaus

    if li_einsaetze is not None:
        quellen.append("ligainsider")
        if li_einsaetze >= 20:
            score += 3.0  # unabhaengige Bestaetigung nennenswerter Einsatzzeit

    return float(np.clip(score, 0.0, 100.0)), "+".join(quellen)


def write_to_planner_db(out: pd.DataFrame, model_r2: float | None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (
            r["player_id"], "se-k00012026",
            float(r["erwartete_startelf_quote"]) if pd.notna(r["erwartete_startelf_quote"]) else None,
            float(r["erwartete_einsatzquote"]) if pd.notna(r["erwartete_einsatzquote"]) else None,
            float(r["einsatzsicherheit_score"]) if pd.notna(r["einsatzsicherheit_score"]) else None,
            r["basis"], model_r2, now,
        )
        for _, r in out.iterrows()
    ]
    conn = db.get_connection()
    conn.executemany(
        """
        INSERT INTO model_einsatzzeit_prediction
            (player_id, season_id, erwartete_startelf_quote, erwartete_einsatzquote,
             einsatzsicherheit_score, basis, model_r2, computed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (player_id, season_id) DO UPDATE SET
            erwartete_startelf_quote = excluded.erwartete_startelf_quote,
            erwartete_einsatzquote = excluded.erwartete_einsatzquote,
            einsatzsicherheit_score = excluded.einsatzsicherheit_score,
            basis = excluded.basis,
            model_r2 = excluded.model_r2,
            computed_at = excluded.computed_at
        """,
        rows,
    )
    conn.commit()
    conn.close()
    print(f"{len(rows)} Zeilen nach model_einsatzzeit_prediction (planner.db) geschrieben.")


def main() -> None:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.get_connection()

    df = load_player_seasons(conn)
    transitions = build_transitions(df)

    unplayed = find_unplayed_seasons(conn)
    target_key = list(zip((transitions["jahr"] + 1).astype(int), transitions["liga_next"].astype(int)))
    is_leak = pd.Series(target_key, index=transitions.index).isin(unplayed)
    n_vorher = len(transitions)
    transitions = transitions[~is_leak]
    print(f"Spiegel-Leak gefiltert: {is_leak.sum()} von {n_vorher} Übergängen entfernt -- {len(transitions)} verbleiben")

    models = {}
    for liga in (1, 2, 3):
        m = fit_einsatz_modell(transitions, liga)
        models[liga] = m
        if m["ok"]:
            print(f"Liga {liga}: n={m['n']}, R^2={m['r2']:.3f}")
            for name, c in zip(m["feature_names"], m["coef"]):
                print(f"   {name:20s} {c:+.4f}")
        else:
            print(f"Liga {liga}: zu wenig Daten (n={m['n']})")

    # Zielkader: Liga 1 2026, jeweils mit Quelldaten aus 2025 (Web-UI-Scope,
    # PROJECT_CONTEXT.md "bewusst auf Liga 1 eingeschraenkt").
    src2025 = df[df["jahr"] == QUELLJAHR].copy()
    tgt2026 = df[(df["jahr"] == ZIELJAHR) & (df["liga"] == 1)][
        ["player_id", "team_id", "position", "market_value"]
    ].rename(columns={"team_id": "team_id_2026", "position": "position_next", "market_value": "market_value_2026"})

    joined = tgt2026.merge(
        src2025.rename(columns={"team_id": "team_id_2025"})[
            ["player_id", "team_id_2025", "liga", "startelf_quote", "einsatzquote", "market_value"]
        ],
        on="player_id", how="left",
    )
    joined["hat_vorsaison"] = joined["einsatzquote"].notna()
    # Vorsaison-Marktwert kann fehlen, obwohl die Vorsaison selbst da ist
    # (z.B. Karaman 2025: player_season-Zeile ohne market_value) -- dann auf
    # den 2026er Marktwert ausweichen statt NaN durch predict_einsatzquote()
    # zu jagen (log(NaN) haette sonst die gesamte Zeile stillschweigend
    # zu NaN gemacht, ohne dass die Vorsaison als fehlend markiert wird).
    joined["market_value"] = joined["market_value"].fillna(joined["market_value_2026"])

    # Geburtsdatum unabhaengig von der Vorsaison nachschlagen (kicker.player,
    # nicht player_season) -- sonst wuerde jeder Spieler OHNE Vorsaison-Zeile
    # (Aufsteiger-Neuzugaenge wie Karetsas) hier durch das anschliessende
    # dropna(subset=["birthday"]) verschwinden, noch bevor der
    # hat_vorsaison=False-Zweig unten ihn behandeln kann -- echter, an
    # Karetsas gefundener Bug im ersten Entwurf.
    birthdays = pd.read_sql_query("SELECT player_id, birthday FROM kicker.player", conn)
    joined = joined.merge(birthdays, on="player_id", how="left")
    joined = joined.dropna(subset=["birthday"])
    joined["age_next"] = joined["birthday"].apply(lambda b: age_at(b, ZIELJAHR))
    joined = joined.dropna(subset=["age_next"])
    joined = joined[joined["position_next"].isin(POSITIONS)]

    us_signale = load_understat_prozesssignale(conn, QUELLJAHR)
    li_signale = load_ligainsider_einsaetze(conn, QUELLJAHR)
    joined = joined.merge(us_signale, on="player_id", how="left")
    joined = joined.merge(li_signale, on="player_id", how="left")

    rows = []
    model1 = models[1]
    for _, r in joined.iterrows():
        hat_vorsaison = bool(r["hat_vorsaison"])
        if not hat_vorsaison:
            # Kein Vorsaison-Datensatz (Aufsteiger-Neuzugang o.ä.) -- Modell
            # bräuchte startelf_quote/einsatzquote der Vorsaison, die es
            # nicht gibt. Bewusst NULL statt geraten, wie hat_vorsaison=0
            # in model_points_prediction auch nicht extrapoliert wird.
            rows.append({
                "player_id": r["player_id"], "erwartete_startelf_quote": None,
                "erwartete_einsatzquote": None, "einsatzsicherheit_score": None,
                "basis": "keine_vorsaison",
            })
            continue

        same_club = r["team_id_2025"] == r["team_id_2026"]
        aufgestiegen = r["liga"] > 1
        abgestiegen = False
        row_feat = r.copy()
        row_feat["same_club"] = same_club
        row_feat["aufgestiegen"] = aufgestiegen
        row_feat["abgestiegen"] = abgestiegen
        row_feat["market_value"] = r["market_value"]

        pred_einsatz = predict_einsatzquote(model1, row_feat)
        # Startelf-Quote separat, aber mit demselben Modelltyp/denselben
        # Merkmalen -- eigenes Ziel (nur startelf statt startelf+joker), aus
        # Aufwandsgründen über das Verhältnis Vorsaison-Startelf/-Einsatz
        # skaliert statt eines zweiten vollen Regressionsmodells.
        verhaeltnis = (r["startelf_quote"] / r["einsatzquote"]) if r["einsatzquote"] > 0 else 0.0
        pred_startelf = pred_einsatz * verhaeltnis

        us_n = r.get("us_n_positionsgruppen")
        us_anteil = r.get("us_minutenanteil")
        li_ein = r.get("li_einsaetze")
        score, basis = einsatzsicherheit_score(
            pred_einsatz,
            us_n if pd.notna(us_n) else None,
            us_anteil if pd.notna(us_anteil) else None,
            r["einsatzquote"],
            li_ein if pd.notna(li_ein) else None,
        )
        rows.append({
            "player_id": r["player_id"], "erwartete_startelf_quote": pred_startelf,
            "erwartete_einsatzquote": pred_einsatz, "einsatzsicherheit_score": score,
            "basis": basis,
        })

    out = pd.DataFrame(rows)
    names = pd.read_sql_query(
        "SELECT player_id, COALESCE(display_long_name, first_name || ' ' || last_name, display_name) AS name FROM kicker.player",
        conn,
    )
    export = out.merge(names, on="player_id", how="left").sort_values("einsatzsicherheit_score", ascending=False)
    export.to_csv(EXPORTS_DIR / "einsatzzeit_2026_liga1.csv", index=False)
    print(f"\n{len(out)} Liga-1-Spieler mit Einsatzzeit-Prognose -> exports/einsatzzeit_2026_liga1.csv")
    print(f"davon ohne Vorsaison (nicht prognostiziert): {(out['basis']=='keine_vorsaison').sum()}")

    write_to_planner_db(out, float(model1["r2"]) if model1.get("ok") else None)
    conn.close()


if __name__ == "__main__":
    main()
