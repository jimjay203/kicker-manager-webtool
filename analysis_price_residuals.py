#!/usr/bin/env python3
"""Preisresiduen -- Kaufliste 2026/27 (PROJECT_CONTEXT.md, Abschnitt 6.2/9.1).

Rein deskriptiv: schätzt, wie der Marktwert einer Saison N+1 aus der
Punkteleistung der Saison N vorhergesagt würde (historisch über alle
verfügbaren Übergänge kalibriert), und vergleicht das mit dem tatsächlich
gesetzten Preis 2026/27. Negative Residuen (tatsächlicher Preis unter dem
vom Modell erwarteten) sind das Kaufsignal.

Kein Modelltraining im ML-Sinn -- eine log-log-OLS-Regression je Liga,
transparent genug, um die Koeffizienten zu lesen. Liest ausschließlich
kicker.db (read-only über db.get_connection()), schreibt nach
planner.db (Tabelle model_price_prediction) und exports/.

Batch-Job, kein Teil des Request-Pfads -- separat ausführen:
    python3 analysis_price_residuals.py
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import db

EXPORTS_DIR = Path(__file__).parent / "exports"

# Regel-Audit (PROJECT_CONTEXT.md 3.1/6.1): Startelf-Bonus 2020 nur +2 (sonst
# +4), Assist-Bonus 2020-2023 nur +1 (ab 2024 +2). rating_starter/rating_assists
# in player_season sind *Punkte* (count * damaliger Bonus); starter/assists
# sind die zugrunde liegenden *counts*. Auf den heutigen Bonus umrechnen, damit
# alle Saisons in einer Regression vergleichbar sind.
def starter_bonus(jahr: int) -> int:
    return 2 if jahr == 2020 else 4


def assist_bonus(jahr: int) -> int:
    return 1 if jahr <= 2023 else 2


def normalized_points(row: pd.Series) -> float:
    starter_pts = (row["starter"] or 0) * 4
    assist_pts = (row["assists"] or 0) * 2
    rest = (row["rating_sum"] or 0) - (row["rating_starter"] or 0) - (row["rating_assists"] or 0)
    return rest + starter_pts + assist_pts


def load_player_seasons(conn: sqlite3.Connection) -> pd.DataFrame:
    df = pd.read_sql_query(
        """
        SELECT ps.player_id, ps.season_id, s.liga, s.jahr, ps.team_id, ps.position,
               ps.market_value, ps.rating_sum, ps.rating_grade, ps.rating_starter,
               ps.starter, ps.rating_assists, ps.assists, p.birthday,
               p.display_long_name
        FROM kicker.player_season ps
        JOIN kicker.season s ON s.season_id = ps.season_id
        JOIN kicker.player p ON p.player_id = ps.player_id
        WHERE ps.team_id IS NOT NULL
        """,
        conn,
    )
    # Manche Spieler haben zwei player_season-Zeilen je Jahr: eine für die
    # erste Mannschaft, eine für die Reserve (z. B. "VfB Stuttgart II" in
    # Liga 3). Ohne Deduplizierung entsteht beim Verknüpfen von Saison N mit
    # N+1 ein Kreuzprodukt, das Liga-1-Statistiken mit Liga-3-Reserve-Zeilen
    # vermischt. Erste Mannschaft (niedrigere Liga-Nummer) gewinnt.
    df = df.sort_values("liga").drop_duplicates(subset=["player_id", "jahr"], keep="first")
    return df


def build_transitions(df: pd.DataFrame) -> pd.DataFrame:
    src = df.copy()
    src["norm_points"] = src.apply(
        lambda r: normalized_points(r) if pd.notna(r["rating_grade"]) else np.nan, axis=1
    )
    nxt = src[["player_id", "jahr", "liga", "market_value", "position"]].copy()
    nxt["jahr"] = nxt["jahr"] - 1  # so joint auf src.jahr == nxt.jahr (== N)
    nxt = nxt.rename(columns={
        "liga": "liga_next", "market_value": "market_value_next", "position": "position_next",
    })

    merged = src.merge(nxt, on=["player_id", "jahr"], how="inner")
    merged = merged.dropna(subset=["norm_points", "market_value", "market_value_next", "birthday"])
    merged = merged[(merged["market_value"] > 0) & (merged["market_value_next"] > 0)]

    def age_at(row) -> float | None:
        try:
            y, m, d = (int(x) for x in row["birthday"].split("-"))
        except (ValueError, AttributeError):
            return None
        return (date(row["jahr"] + 1, 7, 1) - date(y, m, d)).days / 365.25

    merged["age_next"] = merged.apply(age_at, axis=1)
    merged = merged.dropna(subset=["age_next"])
    return merged


POSITIONS = ["GOALKEEPER", "DEFENDER", "MIDFIELDER", "FORWARD"]


def fit_price_model(transitions: pd.DataFrame, liga: int) -> dict:
    """Log-log-OLS je Liga: log(price_next) ~ log(points+1) + log(price) + age + Position."""
    sub = transitions[transitions["liga_next"] == liga].copy()
    sub = sub[sub["position_next"].isin(POSITIONS)]
    n = len(sub)
    if n < 30:
        return {"liga": liga, "n": n, "ok": False}

    y = np.log(sub["market_value_next"].to_numpy())
    x_points = np.log(np.clip(sub["norm_points"].to_numpy(), 0, None) + 1)
    x_price = np.log(sub["market_value"].to_numpy())
    x_age = sub["age_next"].to_numpy()
    pos_dummies = pd.get_dummies(sub["position_next"], columns=POSITIONS).reindex(columns=POSITIONS, fill_value=0)
    X = np.column_stack([
        np.ones(n), x_points, x_price, x_age, x_age ** 2,
        pos_dummies["DEFENDER"].to_numpy(dtype=float),
        pos_dummies["MIDFIELDER"].to_numpy(dtype=float),
        pos_dummies["FORWARD"].to_numpy(dtype=float),
    ])
    coef, residuals_ss, rank, sv = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ coef
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot

    return {
        "liga": liga, "n": n, "ok": True, "coef": coef, "r2": r2,
        "feature_names": ["const", "log_points", "log_price", "age", "age2", "pos_DEF", "pos_MID", "pos_FOR"],
    }


def predict_log_price(model: dict, norm_points: float, market_value: float, age: float, position: str) -> float:
    x = np.array([
        1.0, np.log(max(norm_points, 0) + 1), np.log(market_value), age, age ** 2,
        1.0 if position == "DEFENDER" else 0.0,
        1.0 if position == "MIDFIELDER" else 0.0,
        1.0 if position == "FORWARD" else 0.0,
    ])
    return float(x @ model["coef"])


def build_predictions(df: pd.DataFrame, models: dict[int, dict], jahr_quelle: int, jahr_ziel: int) -> pd.DataFrame:
    src = df[df["jahr"] == jahr_quelle].copy()
    src["norm_points"] = src.apply(
        lambda r: normalized_points(r) if pd.notna(r["rating_grade"]) else np.nan, axis=1
    )
    tgt = df[df["jahr"] == jahr_ziel][
        ["player_id", "liga", "market_value", "position", "team_id"]
    ].rename(columns={
        "liga": "liga_ziel", "market_value": "market_value_ziel",
        "position": "position_ziel", "team_id": "team_id_ziel",
    })

    joined = src.merge(tgt, on="player_id", how="inner")
    joined = joined.dropna(subset=["norm_points", "market_value", "birthday"])
    joined = joined[joined["market_value"] > 0]

    def age_ziel(row) -> float | None:
        try:
            y, m, d = (int(x) for x in row["birthday"].split("-"))
        except (ValueError, AttributeError):
            return None
        return (date(jahr_ziel, 7, 1) - date(y, m, d)).days / 365.25

    joined["age_ziel"] = joined.apply(age_ziel, axis=1)
    joined = joined.dropna(subset=["age_ziel"])
    joined = joined[joined["position_ziel"].isin(POSITIONS)]

    rows = []
    for _, r in joined.iterrows():
        model = models.get(r["liga_ziel"])
        if model is None or not model["ok"]:
            continue
        log_pred = predict_log_price(model, r["norm_points"], r["market_value"], r["age_ziel"], r["position_ziel"])
        pred_price = float(np.exp(log_pred))
        residual_log = float(np.log(r["market_value_ziel"]) - log_pred)
        rows.append({
            "player_id": r["player_id"],
            "display_long_name": r["display_long_name"],
            "liga_ziel": int(r["liga_ziel"]),
            "position_ziel": r["position_ziel"],
            "team_id_ziel": r["team_id_ziel"],
            "norm_points_quelle": r["norm_points"],
            "rating_sum_quelle": r["rating_sum"],
            "market_value_quelle": r["market_value"],
            "market_value_ziel": r["market_value_ziel"],
            "predicted_price_ziel": pred_price,
            "residual_log": residual_log,  # negativ = unter Modellwert = Kaufsignal
            "residual_pct": float(np.exp(residual_log) - 1),
            "age_ziel": r["age_ziel"],
        })
    return pd.DataFrame(rows)


def write_to_planner_db(preds: pd.DataFrame, models: dict, jahr_ziel: int) -> None:
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (
            r["player_id"],
            f"se-k{int(r['liga_ziel']):04d}{jahr_ziel:04d}",
            float(r["predicted_price_ziel"]) if pd.notna(r["predicted_price_ziel"]) else None,
            float(r["residual_pct"]) if pd.notna(r["residual_pct"]) else None,
            float(models[int(r["liga_ziel"])]["r2"]) if models.get(int(r["liga_ziel"]), {}).get("ok") else None,
            now,
        )
        for _, r in preds.iterrows()
    ]
    conn = db.get_connection()
    conn.executemany(
        """
        INSERT INTO model_price_prediction
            (player_id, season_id, predicted_price, residual_pct, model_r2, computed_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (player_id, season_id) DO UPDATE SET
            predicted_price = excluded.predicted_price,
            residual_pct = excluded.residual_pct,
            model_r2 = excluded.model_r2,
            computed_at = excluded.computed_at
        """,
        rows,
    )
    conn.commit()
    conn.close()
    print(f"{len(rows)} Vorhersagen nach model_price_prediction (planner.db) geschrieben.")


def main() -> None:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.get_connection()
    df = load_player_seasons(conn)
    transitions = build_transitions(df)

    print(f"Transitionen gesamt: {len(transitions)}")
    models = {}
    for liga in (1, 2, 3):
        m = fit_price_model(transitions, liga)
        models[liga] = m
        if m["ok"]:
            print(f"Liga {liga}: n={m['n']}, R^2={m['r2']:.3f}")
            for name, c in zip(m["feature_names"], m["coef"]):
                print(f"   {name:12s} {c:+.4f}")
        else:
            print(f"Liga {liga}: zu wenig Daten (n={m['n']})")

    preds = build_predictions(df, models, jahr_quelle=2025, jahr_ziel=2026)
    preds.sort_values("residual_log").to_csv(EXPORTS_DIR / "price_residuals_2026.csv", index=False)
    write_to_planner_db(preds, models, jahr_ziel=2026)
    print(f"\n{len(preds)} Spieler mit Preis-Prognose für 26/27 -> exports/price_residuals_2026.csv")

    conn.close()


if __name__ == "__main__":
    main()
