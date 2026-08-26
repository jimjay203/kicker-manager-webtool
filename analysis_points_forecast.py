#!/usr/bin/env python3
"""Punkteprognose 2026/27 (PROJECT_CONTEXT.md 6.3/9.2, erster Teil).

Wie bei den Preisresiduen: kein Blick in die Zukunft, sondern eine auf allen
historischen Saisonübergängen kalibrierte Regression, angewandt auf die
Saison 2025 als Eingabe für die Prognose 2026. Ziel ist die erwartete
Gesamtpunktzahl der Saison N+1 aus:

- normierten Vorsaisonpunkten (Regeländerungs-Korrektur wie in
  analysis_price_residuals.py)
- Alter, Position
- Vereinswechsel (ja/nein)
- Liga-Wechsel: aufgestiegen / abgestiegen / gleiche Liga
- Team-Prior: Tore/Gegentore des Vereins in der Vorsaison

Zwei an echten Top-Spielern (Kane) aufgefallene Korrekturen gegenüber der
reinen Regression:

1. **Spiegel-Leak.** `build_transitions()` bildet Übergänge, indem es jede
   Saison als "Ziel" der jeweiligen Vorsaison zuordnet -- für den Übergang
   2025->2026 ist "2026" aber laut PROJECT_CONTEXT.md Abschnitt 2 zum
   Ingest-Zeitpunkt nur der Spiegel von 2025 (Saison noch nicht gestartet).
   Ungefiltert lernt das Modell aus 400 von 2291 Liga-1-Zeilen (17,5 %) also
   schlicht "Ziel = Vorsaison", was den log_points-Koeffizienten nach oben
   und den gemeldeten R² künstlich hochzieht. `find_unplayed_seasons()`
   erkennt solche Spiegel-Saisons generisch (0 gespielte Partien) und
   `main()` entfernt die betroffenen Übergänge vor dem Training.
2. **Log-Link-Shrinkage am oberen Rand.** Auch leak-frei bleibt die
   Log-Log-Regression systematisch konservativ, sobald die Vorsaison stark
   war -- über die Holdout-Jahre 2022/23/24 gemessen: Bias bei Vorsaison
   >=300 Punkten (gleiche Liga) +60,7 Punkte bei reiner Regression. Ein
   Blend aus einem gewichteten 3-Saisons-Schnitt der eigenen normierten
   Historie (Gewichte 0,5/0,3/0,2, jeweils nur Liga-1-Saisons) und der
   Regressionsprognose (je 50 %) senkt diesen Bias auf +5,7 bei zugleich
   niedrigerem Gesamt-MAE (40,5 statt 43,1) -- validiert per Backtest über
   drei unabhängige Holdout-Jahre, nicht auf einen Spieler hin
   kalibriert. Gilt nur für Spieler mit Vorsaison in derselben Liga
   (`multi_season_prior()`) -- bei Aufsteigern verschlechtert derselbe Blend
   den Bias (die `aufgestiegen`-Dummy der Regression übernimmt den
   Liga-Wechsel bereits), deshalb dort unverändert reine Regression.
3. **Marktwert-Basislinie für Debütanten ohne jede Historie.** Ein teurer
   Neuzugang ohne eigene Saison in unserer Datenbank (Auslandstransfer wie
   Karetsas, KRC Genk -> BVB) bekam bisher `norm_points=0` als Regressions-
   eingabe -- das Modell sieht dann nur noch Alter/Position/Team-Kontext und
   liefert eine winzige Prognose, obwohl die Redaktion mit dem Marktwert
   bereits ein informiertes Werturteil über den Spieler gefällt hat
   (PROJECT_CONTEXT.md 3.7). `fit_marktwert_baseline_modell()` fittet
   log(Punkte+1) ~ log(Marktwert) + Position NUR auf etablierte Liga-1-
   Spieler (die ihre eigene Vorsaison haben) und liefert für Debütanten
   einen Vergleichswert: was Spieler mit ähnlichem, von der Redaktion
   vergebenem Marktwert tatsächlich punkten. pro Holdout-Jahr (2023/24/25)
   validiert: senkt den MAE gegenüber der Nullannahme um 35-42 %, mit einem
   eigenständigen R² von ~0,50-0,52 -- vergleichbar mit dem R² des
   Haupt-Punktemodells (0,43) selbst, obwohl nur der Marktwert als
   Information einfließt. Ersetzt `norm_points=0` als Eingabe für
   Debütanten, der Rest der Regression (Alter, Team-Kontext) bleibt gleich.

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


def find_unplayed_seasons(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    """(jahr, liga)-Paare ohne ein einziges FINISHED-Spiel -- die
    Spiegel-Saison (PROJECT_CONTEXT.md Abschnitt 2, siehe Moduldocstring
    Punkt 1). Wird jede Saison neu bestimmt statt hart auf ein Jahr codiert,
    damit der Filter automatisch mitwandert, sobald der erste Spieltag
    geladen ist."""
    rows = pd.read_sql_query(
        """
        SELECT s.jahr, s.liga, COUNT(m.match_id) AS n_finished
        FROM kicker.season s
        LEFT JOIN kicker.match m ON m.season_id = s.season_id AND m.state = 'FINISHED'
        GROUP BY s.jahr, s.liga
        """,
        conn,
    )
    unplayed = rows[rows["n_finished"] == 0]
    return set(zip(unplayed["jahr"].astype(int), unplayed["liga"].astype(int)))


def multi_season_prior(
    hist: dict[tuple[str, int], tuple[float, int]],
    player_id: str,
    base_jahr: int,
    weights: tuple[float, ...] = (0.5, 0.3, 0.2),
) -> float | None:
    """Gewichteter Schnitt der normierten Punkte aus bis zu drei
    Liga-1-Saisons (base_jahr, base_jahr-1, base_jahr-2). Nur Liga-1-Zeilen
    zählen -- bei einem Aufsteiger wäre eine Liga-2-Saison in der Mischung
    kein Vorsaison-Prior mehr, sondern ein anderer Wettbewerb (siehe
    Moduldocstring Punkt 2, dort bewusst nur für gleiche Liga verwendet).
    None, wenn keine der drei Saisons als Liga-1-Zeile vorliegt."""
    vals, ws = [], []
    for offset, w in enumerate(weights):
        rec = hist.get((player_id, base_jahr - offset))
        if rec is not None and rec[1] == 1:
            vals.append(rec[0])
            ws.append(w)
    if not vals:
        return None
    return float(np.average(vals, weights=ws))


def fit_marktwert_baseline_modell(df: pd.DataFrame, liga: int) -> dict:
    """log(Punkte+1) ~ log(Marktwert) + Position, NUR auf etablierte
    Spieler (haben norm_points aus ihrer eigenen Vorsaison) -- liefert eine
    Vergleichswert-Basis für Debütanten ohne jede Historie (Moduldocstring
    Punkt 3). df hier ist die volle, jahresweise player_seasons-Tabelle
    (nicht die Übergänge) -- Ziel ist die Marktwert->Punkte-Beziehung
    innerhalb derselben Saison, keine Saison-zu-Saison-Prognose."""
    sub = df[(df["liga"] == liga) & df["norm_points"].notna() & (df["market_value"] > 0)]
    sub = sub[sub["position"].isin(POSITIONS)]
    n = len(sub)
    if n < 30:
        return {"liga": liga, "n": n, "ok": False}
    y = np.log(np.clip(sub["norm_points"].to_numpy(dtype=float), 0, None) + 1)
    pos_dummies = pd.get_dummies(sub["position"]).reindex(columns=POSITIONS, fill_value=0)
    X = np.column_stack([
        np.ones(n), np.log(np.clip(sub["market_value"].to_numpy(dtype=float), 1, None)),
        pos_dummies["DEFENDER"].to_numpy(dtype=float),
        pos_dummies["MIDFIELDER"].to_numpy(dtype=float),
        pos_dummies["FORWARD"].to_numpy(dtype=float),
    ])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ coef
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return {
        "liga": liga, "n": n, "ok": True, "coef": coef, "r2": r2,
        "feature_names": ["const", "log_market_value", "pos_DEF", "pos_MID", "pos_FOR"],
    }


# Startelf-Wahrscheinlichkeit je Talent-Annotation (annotate_talent.py).
# Warum das gebraucht wird: die Marktwert-Basislinie sagt vorher, was ein
# DURCHSCHNITTLICHER Spieler dieses Marktwerts holt -- Ergänzungsspieler,
# Rotationsspieler und Verletzte eingerechnet. Für einen Debütanten, von dem
# recherchiert ist, dass er gesetzt spielt, ist das die falsche Bezugsgröße.
# Gemessen an 433 Spieler-Saisons mit >=24 Startelfeinsätzen (Liga 1,
# 2022-2025): Median 156 Punkte, nur 8 davon unter 60. Die unbedingte
# Basislinie lieferte für zwei recherchierte Stammspieler (Karetsas 2,6 Mio.,
# De Cat 2,2 Mio.) dagegen 56 bzw. 44 Punkte -- unterhalb des 2. Perzentils
# dessen, was ein Stammspieler real erreicht.
#
# UNGEPRÜFTE KALIBRIERUNG, bewusst so stehengelassen: 0,85 für 'gesetzt' liegt
# weit über der historischen BASISRATE. Von 689 Spielern mit ihrer ersten
# Liga-1-Saison 2021-2025 wurden nur 25-36 % im ersten Jahr Stammspieler
# (>=24 Starts) -- selbst über 3,0 Mio. Marktwert nur 36 %. Wer es wurde, kam
# im Median auf 150-165 Punkte, wer nicht, auf 48-72. 0,85 ist also nur
# gerechtfertigt, wenn die Recherche echte Stammspieler deutlich besser trifft
# als der Marktwert allein -- plausibel bei belegten Startelfeinsätzen
# (Startelfprognose, Pokal-/Supercup-Einsatz), schwächer bei reinen
# Prognoseartikeln. Ob es trägt, zeigt erst die Saison; weil die Annotationen
# historisiert sind (gueltig_ab/gueltig_bis), ist die Auswertung am
# Saisonende möglich: Anteil der 'gesetzt'-Annotationen vom 26.08.2026, die
# tatsächlich >=24 Startelfeinsätze erreicht haben.
P_STARTELF = {
    "gesetzt": 0.85,
    "aufwaerts": 0.65,
    "neuzugang_unklar": 0.45,
    "rotation": 0.40,
    "verletzt_laengerfristig": 0.25,
    "abgeschlagen": 0.10,
}


def fit_startelf_baseline(df: pd.DataFrame, liga: int, min_starter: int = 24) -> dict:
    """Wie `fit_marktwert_baseline_modell()`, aber NUR auf Spielern mit
    gesichertem Stammplatz (>=`min_starter` Startelfeinsätze). Liefert die
    bedingte Erwartung "was holt ein Spieler dieses Marktwerts, WENN er
    durchspielt" -- die richtige Bezugsgröße für einen Debütanten, dessen
    Stammplatz recherchiert ist."""
    sub = df[(df["liga"] == liga) & df["norm_points"].notna() & (df["market_value"] > 0)]
    sub = sub[sub["position"].isin(POSITIONS) & (sub["starter"] >= min_starter)]
    n = len(sub)
    if n < 30:
        return {"liga": liga, "n": n, "ok": False}
    y = np.log(np.clip(sub["norm_points"].to_numpy(dtype=float), 0, None) + 1)
    pos_dummies = pd.get_dummies(sub["position"]).reindex(columns=POSITIONS, fill_value=0)
    X = np.column_stack([
        np.ones(n), np.log(np.clip(sub["market_value"].to_numpy(dtype=float), 1, None)),
        pos_dummies["DEFENDER"].to_numpy(dtype=float),
        pos_dummies["MIDFIELDER"].to_numpy(dtype=float),
        pos_dummies["FORWARD"].to_numpy(dtype=float),
    ])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ coef
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    return {
        "liga": liga, "n": n, "ok": True, "coef": coef,
        "r2": 1 - ss_res / ss_tot if ss_tot > 0 else float("nan"),
        "feature_names": ["const", "log_market_value", "pos_DEF", "pos_MID", "pos_FOR"],
    }


def debuetant_prognose(mw_modell: dict, st_modell: dict, market_value: float, position: str,
                        talent_wert: str | None, konfidenz: int | None) -> float:
    """Mischung aus unbedingter und Stammspieler-Basislinie, gewichtet mit
    der recherchierten Startelf-Wahrscheinlichkeit und der Konfidenz der
    Einschätzung. Ohne Annotation bleibt es bei der unbedingten Basislinie --
    dann ist über den Spieler nichts bekannt, was eine Anhebung rechtfertigt."""
    unbedingt = predict_marktwert_baseline(mw_modell, market_value, position) if mw_modell["ok"] else 0.0
    if not talent_wert or not st_modell.get("ok"):
        return unbedingt
    p = P_STARTELF.get(talent_wert)
    if p is None:
        return unbedingt
    stamm = predict_marktwert_baseline(st_modell, market_value, position)
    gemischt = p * stamm + (1 - p) * unbedingt
    # Konfidenz der Annotation zieht Richtung unbedingter Basislinie zurück:
    # eine vorsichtige Einschätzung (konfidenz 45) soll nicht denselben
    # Ausschlag haben wie eine mehrfach belegte (konfidenz 85).
    k = (konfidenz if konfidenz is not None else 50) / 100.0
    return k * gemischt + (1 - k) * unbedingt


def predict_marktwert_baseline(model: dict, market_value: float, position: str) -> float:
    x = np.array([
        1.0, np.log(max(market_value, 1)),
        1.0 if position == "DEFENDER" else 0.0,
        1.0 if position == "MIDFIELDER" else 0.0,
        1.0 if position == "FORWARD" else 0.0,
    ])
    log_pred = float(x @ model["coef"])
    return float(np.exp(log_pred) - 1)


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

    # Spiegel-Leak raus, bevor trainiert wird (Moduldocstring Punkt 1): ein
    # Übergang zählt nicht als Trainingsbeispiel, wenn seine Zielsaison zum
    # Ingest-Zeitpunkt noch gar nicht gespielt wurde. "jahr" ist hier die
    # Quellsaison, die Zielsaison ist jahr+1 in liga_next (build_transitions
    # verschiebt beim nxt-Join nur das Label, nicht die echte Liga).
    unplayed = find_unplayed_seasons(conn)
    target_key = list(zip((transitions["jahr"] + 1).astype(int), transitions["liga_next"].astype(int)))
    is_leak = pd.Series(target_key, index=transitions.index).isin(unplayed)
    n_vorher = len(transitions)
    transitions = transitions[~is_leak]
    print(f"Spiegel-Leak gefiltert: {is_leak.sum()} von {n_vorher} Übergängen entfernt "
          f"(Zielsaison war ungespielt) -- {len(transitions)} verbleiben")

    # Nachschlagetabelle für multi_season_prior(): normierte Punkte je
    # (player_id, jahr) über alle Ligen, Basis für den Blend unten.
    df_norm = df.copy()
    df_norm["norm"] = df_norm.apply(
        lambda r: normalized_points(r) if pd.notna(r["rating_grade"]) else np.nan, axis=1
    )
    hist_norm = {
        (r.player_id, int(r.jahr)): (r.norm, int(r.liga))
        for r in df_norm[["player_id", "jahr", "liga", "norm"]].dropna(subset=["norm"]).itertuples()
    }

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

    # Marktwert-Basislinie für Debütanten ohne Historie (Moduldocstring
    # Punkt 3) -- df_norm trägt "norm" statt "norm_points", umbenennen für
    # fit_marktwert_baseline_modell(). Nur Liga 1 nötig, da nur dorthin
    # prognostiziert wird.
    mw_modell = fit_marktwert_baseline_modell(df_norm.rename(columns={"norm": "norm_points"}), liga=1)
    if mw_modell["ok"]:
        print(f"\nMarktwert-Basislinie (Debütanten) Liga 1: n={mw_modell['n']}, R^2={mw_modell['r2']:.3f}")
        for name, c in zip(mw_modell["feature_names"], mw_modell["coef"]):
            print(f"   {name:16s} {c:+.4f}")
    else:
        print(f"\nMarktwert-Basislinie: zu wenig Daten (n={mw_modell['n']})")

    st_modell = fit_startelf_baseline(df_norm.rename(columns={"norm": "norm_points"}), liga=1)
    if st_modell["ok"]:
        print(f"Stammspieler-Basislinie (>=24 Starts): n={st_modell['n']}, R^2={st_modell['r2']:.3f}")

    # Recherchierte Talent-Einschätzungen -- entscheiden, ob ein Debütant als
    # Stammspieler oder als Durchschnittsspieler seines Marktwerts angesetzt wird.
    talent = pd.read_sql_query(
        """
        SELECT entity_id AS player_id, wert AS talent_wert, konfidenz
        FROM annotation
        WHERE entity_typ = 'player' AND schluessel = 'talent' AND gueltig_bis IS NULL
        """,
        conn,
    ).drop_duplicates("player_id").set_index("player_id")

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

    # Startelfeinsätze und die dabei geholten Punkte der Vorsaison. Für einen
    # Spieler, der 2025 nur Teilzeit gespielt hat und 2026 als Stammspieler
    # recherchiert ist, ist die rohe Saisonsumme der falsche Regressions-
    # Eingang: sie misst nicht seine Qualität, sondern seine Einsatzzeit.
    # Gemessen an 40 solcher Fälle 2021-2024 (5-14 Starts in t, >=24 in t+1)
    # unterschätzt die rohe Vorsaison die Folgesaison um 84 Punkte, die
    # Fortschreibung "Punkte je Start x 28" nur noch um 27 (MAE 84 -> 51).
    starts25 = pd.read_sql_query(
        """
        SELECT pm.player_id,
               COUNT(*) AS starts_2025,
               SUM(pm.points) AS punkte_als_starter_2025
        FROM kicker.player_match pm
        JOIN kicker.match m ON m.match_id = pm.match_id
        JOIN kicker.season s ON s.season_id = m.season_id
        WHERE s.jahr = 2025 AND s.liga = 1 AND pm.status = 'STARTER'
        GROUP BY pm.player_id
        """,
        conn,
    )
    joined = joined.merge(starts25, on="player_id", how="left")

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
            # Marktwert-Basislinie statt norm_points=0 (Moduldocstring
            # Punkt 3), bei recherchiertem Stammplatz auf die bedingte
            # Stammspieler-Basislinie angehoben (siehe P_STARTELF).
            if pd.notna(r["market_value_2026"]) and r["market_value_2026"] > 0:
                t = talent.loc[r["player_id"]] if r["player_id"] in talent.index else None
                norm_points = debuetant_prognose(
                    mw_modell, st_modell, r["market_value_2026"], r["position_2026"],
                    t["talent_wert"] if t is not None else None,
                    int(t["konfidenz"]) if t is not None and pd.notna(t["konfidenz"]) else None,
                )
            else:
                norm_points = 0.0
        abgestiegen = False
        t_row = talent.loc[r["player_id"]] if r["player_id"] in talent.index else None

        basislinie_verwendet = False
        if not hat_vorsaison:
            basislinie_verwendet = True
            # Für Debütanten ist `norm_points` bereits eine Punkteprognose FÜR
            # 2026 (die Marktwert-Basislinie sagt die Punkte derselben Saison
            # aus dem Marktwert vorher), nicht die Vorsaisonleistung. Sie
            # zusätzlich durch die Übergangs-Regression zu schicken, schrumpft
            # sie ein zweites Mal (log_points-Koeffizient 0,55) -- gemessen:
            # aus 132 erwarteten Punkten wurden dadurch 68.
            pred = norm_points
        elif t_row is not None and (aufgestiegen or r["position_2026"] == "GOALKEEPER"):
            # TORHÜTER MIT RECHERCHIERTER ROLLE: die Übergangsregression ist für
            # Torhüter strukturell unbrauchbar, weil ihr Ergebnis fast binär ist
            # -- wer spielt, holt viel; wer nicht spielt, holt nichts. Gemessen
            # an 37 Torwart-Stammsaisons 2021-2024: Median 210 Punkte, 62 %
            # bleiben Stammspieler (die höchste Beständigkeit aller Positionen),
            # Median in t+1 dann 213. Die log-lineare Regression mittelt diese
            # zwei Gipfel über die vielen punktlosen Ersatztorhüter hinweg und
            # gibt der Position deshalb den negativsten Dummy von allen
            # (DEF/MID/FOR liegen +0,43 bis +0,51 darüber). Konkret: 206 Punkte
            # Vorsaison ergeben für einen Torhüter 82, für einen Mittelfeld-
            # spieler 137 -- genau verkehrt herum. Die Mischung aus Startelf-
            # Wahrscheinlichkeit und Stammspieler-Basislinie bildet die
            # Zweigipfligkeit dagegen direkt ab.
            #
            # AUFSTEIGER MIT RECHERCHIERTER ROLLE: die Vorsaison lag in Liga 2,
            # ihre Punkte sind kein gültiger Liga-1-Prädiktor (dieselbe Falle
            # wie beim fehlenden Liga-Filter im Simulator, siehe
            # optimizer_simulator.py). Die Regression fängt das über die
            # `aufgestiegen`-Dummy zwar im DURCHSCHNITT auf, nicht aber für
            # einen Spieler, dessen Stammplatz belegt ist.
            #
            # Real aufgefallen an den Aufsteiger-Torhütern: Karius, Noll und
            # Kristof sind als gesetzte Nummer eins recherchiert (Konfidenz 80),
            # bekamen über die Regression aber 25-34 Punkte. Ein Liga-1-
            # Stammtorwart holt gemessen an 70 Spieler-Saisons 2021-2025 im
            # Median 210 Punkte und ist nie unter 114 geblieben.
            basislinie_verwendet = True
            pred = debuetant_prognose(
                mw_modell, st_modell, r["market_value_2026"], r["position_2026"],
                t_row["talent_wert"],
                int(t_row["konfidenz"]) if pd.notna(t_row["konfidenz"]) else None,
            )
        else:
            if (t_row is not None and t_row["talent_wert"] in ("gesetzt", "aufwaerts")
                    and pd.notna(r["starts_2025"]) and 5 <= r["starts_2025"] <= 14
                    and r["starts_2025"] > 0):
                # Teilzeitspieler, für 2026 als Stammspieler recherchiert:
                # Einsatzzeit hochrechnen, Qualität aus den eigenen Startelf-
                # spielen behalten. Die Regression übernimmt danach wie üblich
                # die Schrumpfung von Saison t auf t+1.
                norm_points = max(
                    norm_points,
                    r["punkte_als_starter_2025"] / r["starts_2025"] * 28.0,
                )
            pred = predict(model, norm_points, r["age_2026"], gf_avg, ga_avg,
                           same_club, aufgestiegen, abgestiegen, r["position_2026"])

        # Blend gegen Log-Link-Shrinkage (Moduldocstring Punkt 2) -- nur bei
        # Vorsaison in derselben Liga, siehe multi_season_prior()-Docstring
        # für die Begründung gegen Aufsteiger.
        #
        # NICHT nach der Stammspieler-Basislinie: der Blend korrigiert die
        # Schrumpfung der Übergangs-REGRESSION. Läuft die Prognose über die
        # Basislinie, ist sie nie durch die Regression gegangen, und der
        # Dreijahres-Prior misst genau die Reservistenzeit, aus der der
        # Spieler gerade herauskommt. Gemessen an Werders Karl Hein: 142
        # Punkte aus der Basislinie, durch den Blend mit seinem Prior aus
        # zwei Einsätzen auf 80 halbiert -- die Basislinien-Korrektur wäre
        # damit zur Hälfte wieder aufgehoben gewesen.
        geblendet = False
        if hat_vorsaison and not aufgestiegen and not basislinie_verwendet:
            prior3 = multi_season_prior(hist_norm, r["player_id"], 2025)
            if prior3 is not None:
                pred = 0.5 * prior3 + 0.5 * pred
                geblendet = True

        rows.append({
            "geblendet": geblendet,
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
    print(f"davon geblendet (Vorsaison gleiche Liga, Moduldocstring Punkt 2): {int(out['geblendet'].sum())}")
    n_debut_mit_basis = int(((~out['hat_vorsaison']) & (out['norm_points_2025'] > 0)).sum())
    print(f"davon Debütanten mit Marktwert-Basislinie statt 0 (Moduldocstring Punkt 3): {n_debut_mit_basis}")
    write_to_planner_db(out, model, "se-k00012026")

    conn.close()


if __name__ == "__main__":
    main()
