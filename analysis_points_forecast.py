#!/usr/bin/env python3
"""Punkteprognose 2026/27 (PROJECT_CONTEXT.md 6.3/9.2, erster Teil).

Wie bei den Preisresiduen: kein Blick in die Zukunft, sondern eine auf allen
historischen Saisonübergängen 2020-2025 kalibrierte Regression, angewandt auf
die Saison 2025 als Eingabe für die Prognose 2026. Ziel ist die erwartete
Gesamtpunktzahl der Saison N+1 aus:

- normierten Vorsaisonpunkten (Regeländerungs-Korrektur wie in
  analysis_price_residuals.py)
- Alter, Position
- Vereinswechsel (ja/nein)
- Liga-Wechsel: aufgestiegen / abgestiegen / gleiche Liga
- Team-Prior: Tore/Gegentore des Vereins in der Vorsaison

Liest ausschließlich kicker.db (read-only), schreibt CSV + planner.db
(Tabelle model_points_prediction). Batch-Job, separat ausführen:
    python3 analysis_points_forecast.py
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import db
from analysis_price_residuals import normalized_points, load_player_seasons, POSITIONS

EXPORTS_DIR = Path(__file__).parent / "exports"


def load_team_priors(conn: sqlite3.Connection) -> pd.DataFrame:
    """Tore/Gegentore je Team und Saison (kicker-Spieldaten), als Prior für die Folgesaison."""
    df = pd.read_sql_query(
        """
        SELECT s.jahr, s.liga, m.home_team_id AS team_id, m.home_score AS gf, m.guest_score AS ga
        FROM kicker.match m JOIN kicker.season s ON s.season_id = m.season_id
        WHERE m.state = 'FINISHED'
        UNION ALL
        SELECT s.jahr, s.liga, m.guest_team_id AS team_id, m.guest_score AS gf, m.home_score AS ga
        FROM kicker.match m JOIN kicker.season s ON s.season_id = m.season_id
        WHERE m.state = 'FINISHED'
        """,
        conn,
    )
    agg = df.groupby(["jahr", "team_id"]).agg(gf_avg=("gf", "mean"), ga_avg=("ga", "mean"), n=("gf", "size")).reset_index()
    return agg


def age_at(birthday: str, jahr: int) -> float | None:
    try:
        y, m, d = (int(x) for x in birthday.split("-"))
    except (ValueError, AttributeError, TypeError):
        return None
    return (date(jahr, 7, 1) - date(y, m, d)).days / 365.25


def build_transitions(df: pd.DataFrame, priors: pd.DataFrame) -> pd.DataFrame:
    src = df.copy()
    src["norm_points"] = src.apply(
        lambda r: normalized_points(r) if pd.notna(r["rating_grade"]) else np.nan, axis=1
    )
    src = src.merge(priors, on=["jahr", "team_id"], how="left")

    nxt = src[["player_id", "jahr", "liga", "position", "team_id", "norm_points"]].copy()
    nxt["jahr"] = nxt["jahr"] - 1
    nxt = nxt.rename(columns={
        "liga": "liga_next", "position": "position_next", "team_id": "team_id_next",
        "norm_points": "norm_points_target",
    })

    merged = src.merge(nxt, on=["player_id", "jahr"], how="inner")
    merged = merged.dropna(subset=["norm_points", "norm_points_target", "birthday"])
    merged["age_next"] = merged.apply(lambda r: age_at(r["birthday"], r["jahr"] + 1), axis=1)
    merged = merged.dropna(subset=["age_next"])
    merged["same_club"] = (merged["team_id"] == merged["team_id_next"]).astype(float)
    merged["aufgestiegen"] = (merged["liga"] > merged["liga_next"]).astype(float)
    merged["abgestiegen"] = (merged["liga"] < merged["liga_next"]).astype(float)
    return merged


def fit_points_model(transitions: pd.DataFrame, liga: int) -> dict:
    sub = transitions[transitions["liga_next"] == liga].copy()
    sub = sub[sub["position_next"].isin(POSITIONS)]
    sub = sub.dropna(subset=["gf_avg", "ga_avg"])
    n = len(sub)
    if n < 30:
        return {"liga": liga, "n": n, "ok": False}

    y = np.log(np.clip(sub["norm_points_target"].to_numpy(), 0, None) + 1)
    x_points = np.log(np.clip(sub["norm_points"].to_numpy(), 0, None) + 1)
    x_age = sub["age_next"].to_numpy()
    x_gf = sub["gf_avg"].to_numpy()
    x_ga = sub["ga_avg"].to_numpy()
    pos_dummies = pd.get_dummies(sub["position_next"]).reindex(columns=POSITIONS, fill_value=0)
    X = np.column_stack([
        np.ones(n), x_points, x_age, x_age ** 2, x_gf, x_ga,
        sub["same_club"].to_numpy(dtype=float),
        sub["aufgestiegen"].to_numpy(dtype=float),
        sub["abgestiegen"].to_numpy(dtype=float),
        pos_dummies["DEFENDER"].to_numpy(dtype=float),
        pos_dummies["MIDFIELDER"].to_numpy(dtype=float),
        pos_dummies["FORWARD"].to_numpy(dtype=float),
    ])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ coef
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot
    return {
        "liga": liga, "n": n, "ok": True, "coef": coef, "r2": r2,
        "feature_names": ["const", "log_points", "age", "age2", "gf_avg", "ga_avg",
                           "same_club", "aufgestiegen", "abgestiegen", "pos_DEF", "pos_MID", "pos_FOR"],
    }


def predict(model: dict, norm_points: float, age: float, gf_avg: float, ga_avg: float,
            same_club: bool, aufgestiegen: bool, abgestiegen: bool, position: str) -> float:
    x = np.array([
        1.0, np.log(max(norm_points, 0) + 1), age, age ** 2, gf_avg, ga_avg,
        1.0 if same_club else 0.0, 1.0 if aufgestiegen else 0.0, 1.0 if abgestiegen else 0.0,
        1.0 if position == "DEFENDER" else 0.0,
        1.0 if position == "MIDFIELDER" else 0.0,
        1.0 if position == "FORWARD" else 0.0,
    ])
    log_pred = float(x @ model["coef"])
    return float(np.exp(log_pred) - 1)


def write_to_planner_db(out: pd.DataFrame, model: dict, season_id_ziel: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    r2 = float(model["r2"]) if model.get("ok") else None
    rows = [
        (
            r["player_id"], season_id_ziel,
            float(r["predicted_points_ziel"]) if pd.notna(r["predicted_points_ziel"]) else None,
            int(bool(r["hat_vorsaison"])),
            r2, now,
        )
        for _, r in out.iterrows()
    ]
    conn = db.get_connection()
    conn.executemany(
        """
        INSERT INTO model_points_prediction
            (player_id, season_id, predicted_points, hat_vorsaison, model_r2, computed_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (player_id, season_id) DO UPDATE SET
            predicted_points = excluded.predicted_points,
            hat_vorsaison = excluded.hat_vorsaison,
            model_r2 = excluded.model_r2,
            computed_at = excluded.computed_at
        """,
        rows,
    )
    conn.commit()
    conn.close()
    print(f"{len(rows)} Vorhersagen nach model_points_prediction (planner.db) geschrieben.")


def main() -> None:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.get_connection()
    df = load_player_seasons(conn)
    priors = load_team_priors(conn)
    transitions = build_transitions(df, priors)

    print(f"Transitionen: {len(transitions)}")
    models = {}
    for liga in (1, 2, 3):
        m = fit_points_model(transitions, liga)
        models[liga] = m
        if m["ok"]:
            print(f"Liga {liga}: n={m['n']}, R^2={m['r2']:.3f}")
            for name, c in zip(m["feature_names"], m["coef"]):
                print(f"   {name:12s} {c:+.4f}")
        else:
            print(f"Liga {liga}: zu wenig Daten (n={m['n']})")

    # Prognose 2026, nur Liga-1-Zielkader -- Werkzeug ist auf Liga 1
    # eingeschränkt (PROJECT_CONTEXT.md 0, README.md). LEFT JOIN von der
    # vollen 2026-Kadergrundgesamtheit auf die 2025-Historie -- ein INNER
    # JOIN hätte Spieler ganz ohne 2025-Datensatz (Aufsteiger-Neuzugänge)
    # stillschweigend verworfen.
    src2025 = df[df["jahr"] == 2025].copy()
    src2025["norm_points"] = src2025.apply(
        lambda r: normalized_points(r) if pd.notna(r["rating_grade"]) else np.nan, axis=1
    )
    src2025 = src2025.merge(priors[priors["jahr"] == 2025], on=["jahr", "team_id"], how="left")

    tgt2026 = df[(df["jahr"] == 2026) & (df["liga"] == 1)][
        ["player_id", "team_id", "position", "market_value"]
    ].rename(columns={"team_id": "team_id_2026", "position": "position_2026", "market_value": "market_value_2026"})

    names = pd.read_sql_query(
        "SELECT player_id, COALESCE(display_long_name, first_name || ' ' || last_name, display_name) AS full_name, birthday "
        "FROM kicker.player",
        conn,
    )
    team_names = pd.read_sql_query("SELECT team_id, name FROM kicker.team", conn)
    priors_2025 = priors[priors["jahr"] == 2025][["team_id", "gf_avg", "ga_avg"]]

    joined = tgt2026.merge(
        src2025.rename(columns={"team_id": "team_id_2025"})[
            ["player_id", "team_id_2025", "liga", "norm_points", "gf_avg", "ga_avg"]
        ],
        on="player_id", how="left",
    )
    joined["hat_vorsaison"] = joined["norm_points"].notna()
    joined = joined.merge(names, on="player_id", how="left")
    joined = joined.dropna(subset=["birthday"])
    joined["age_2026"] = joined["birthday"].apply(lambda b: age_at(b, 2026))
    joined = joined.dropna(subset=["age_2026"])
    joined = joined[joined["position_2026"].isin(POSITIONS)]
    joined = joined.merge(
        team_names.rename(columns={"team_id": "team_id_2026", "name": "verein_name_2026"}),
        on="team_id_2026", how="left",
    )
    joined = joined.merge(
        priors_2025.rename(columns={"team_id": "team_id_2026", "gf_avg": "gf_avg_2026club", "ga_avg": "ga_avg_2026club"}),
        on="team_id_2026", how="left",
    )

    rows = []
    model = models[1]
    for _, r in joined.iterrows():
        hat_vorsaison = bool(r["hat_vorsaison"])
        if hat_vorsaison:
            same_club = r["team_id_2025"] == r["team_id_2026"]
            aufgestiegen = r["liga"] > 1
            gf_avg = r["gf_avg"] if pd.notna(r["gf_avg"]) else r["gf_avg_2026club"]
            ga_avg = r["ga_avg"] if pd.notna(r["ga_avg"]) else r["ga_avg_2026club"]
            norm_points = r["norm_points"]
        else:
            same_club = False
            aufgestiegen = False
            gf_avg = r["gf_avg_2026club"] if pd.notna(r["gf_avg_2026club"]) else joined["gf_avg_2026club"].mean()
            ga_avg = r["ga_avg_2026club"] if pd.notna(r["ga_avg_2026club"]) else joined["ga_avg_2026club"].mean()
            norm_points = 0.0
        abgestiegen = False
        pred = predict(model, norm_points, r["age_2026"], gf_avg, ga_avg, same_club, aufgestiegen, abgestiegen, r["position_2026"])
        rows.append({
            "hat_vorsaison": hat_vorsaison,
            "player_id": r["player_id"],
            "name": r["full_name"],
            "verein_2026": r["verein_name_2026"],
            "position_2026": r["position_2026"],
            "age_2026": r["age_2026"],
            "market_value_2026": r["market_value_2026"],
            "norm_points_2025": norm_points,
            "aufgestiegen": aufgestiegen,
            "predicted_points_ziel": pred,
            "predicted_points_per_million": pred / (r["market_value_2026"] / 1e6) if r["market_value_2026"] else None,
        })
    out = pd.DataFrame(rows).sort_values("predicted_points_ziel", ascending=False)
    out.to_csv(EXPORTS_DIR / "points_forecast_2026_liga1.csv", index=False)
    print(f"\n{len(out)} Liga-1-Spieler mit Punkteprognose -> exports/points_forecast_2026_liga1.csv")
    write_to_planner_db(out, model, "se-k00012026")

    conn.close()


if __name__ == "__main__":
    main()
