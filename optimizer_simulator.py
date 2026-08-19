"""Saison-Simulator (PROJECT_CONTEXT.md 9.3/9.4).

Warum: die Summe der erwarteten Punkte aller 22 Kaderplätze ist die falsche
Zielgröße (9.3) -- gewertet wird nur die jeweils beste aufstellbare Elf pro
Spieltag, Bankplätze sind Optionswert. Dieser Simulator zieht pro
simulierter Saison für jeden Spieltag einen Punktewert je Spieler per
Bootstrap aus seinen eigenen historischen `player_match.points`-Zeilen
(nicht aus einer parametrischen Verteilung -- Managerpunkte sind sprunghaft,
siehe 9.4), wählt die nach den 7 zulässigen Formationen (3.2) beste Elf und
summiert. Über tausende Saisons ergibt das eine Verteilung, aus der Median
und unteres Quantil (4.2 -- Robustheit vor Erwartungswert) berichtet werden,
nicht der Mittelwert.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import numpy as np
import pandas as pd

# Die 7 zulässigen Formationen (3-4-3 ... 5-4-1), als (Abwehr, Mittelfeld,
# Sturm) -- Torwart ist immer exakt 1 und separat behandelt.
FORMATIONS = [(3, 4, 3), (3, 5, 2), (4, 3, 3), (4, 4, 2), (4, 5, 1), (5, 3, 2), (5, 4, 1)]

FALLBACK_SEASONS = (2024, 2025)
MIN_HISTORY = 10  # ab wie vielen echten Zeilen kein Fallback nötig ist


@dataclass
class PlayerBootstrapPool:
    player_id: str
    position: str
    samples: np.ndarray  # eigene oder positionsgepoolte, ggf. reskaliert


def load_bootstrap_pools(conn: sqlite3.Connection, player_positions: dict[str, str]) -> dict[str, PlayerBootstrapPool]:
    """Für jeden Spieler sein empirisches Punkte-je-Spiel-Sample. Bei zu
    wenig eigener Historie (Debütanten, Aufsteiger-Neuzugänge) Fallback auf
    positionsgepoolte Werte, multiplikativ auf die eigene Prognose skaliert
    (model_points_prediction), damit die Streuung realistisch bleibt, das
    Niveau aber zum Spieler passt."""
    placeholders = ",".join("?" * len(FALLBACK_SEASONS))
    own_rows = pd.read_sql_query(
        f"""
        SELECT pm.player_id, pm.points
        FROM kicker.player_match pm
        JOIN kicker.match m ON m.match_id = pm.match_id
        JOIN kicker.season s ON s.season_id = m.season_id
        WHERE s.jahr IN ({placeholders}) AND m.state = 'FINISHED'
        """,
        conn, params=FALLBACK_SEASONS,
    )
    pos_rows = pd.read_sql_query(
        f"""
        SELECT ps.position, pm.points
        FROM kicker.player_match pm
        JOIN kicker.match m ON m.match_id = pm.match_id
        JOIN kicker.season s ON s.season_id = m.season_id
        JOIN kicker.player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
        WHERE s.jahr IN ({placeholders}) AND m.state = 'FINISHED'
        """,
        conn, params=FALLBACK_SEASONS,
    )
    predicted = pd.read_sql_query(
        "SELECT player_id, predicted_points FROM model_points_prediction WHERE season_id = 'se-k00012026'",
        conn,
    ).set_index("player_id")["predicted_points"].to_dict()

    own_by_player = {pid: g["points"].to_numpy(dtype=float) for pid, g in own_rows.groupby("player_id")}
    pos_pool = {pos: g["points"].to_numpy(dtype=float) for pos, g in pos_rows.groupby("position")}

    pools: dict[str, PlayerBootstrapPool] = {}
    for player_id, position in player_positions.items():
        own = own_by_player.get(player_id, np.array([]))
        if len(own) >= MIN_HISTORY:
            pools[player_id] = PlayerBootstrapPool(player_id, position, own)
            continue

        fallback = pos_pool.get(position, np.array([0.0]))
        if len(fallback) == 0:
            fallback = np.array([0.0])
        target_avg = predicted.get(player_id)
        if target_avg is not None and fallback.mean() != 0:
            # 34 Spieltage als Bezugsgröße für die Prognose, auf den
            # Positionsschnitt pro Spiel reskaliert.
            scale = (target_avg / 34.0) / (fallback.mean() if fallback.mean() != 0 else 1.0)
            scale = max(scale, 0.0)
            fallback = fallback * scale
        pools[player_id] = PlayerBootstrapPool(player_id, position, fallback)
    return pools


def simulate_season_totals(
    squad: pd.DataFrame,
    pools: dict[str, PlayerBootstrapPool],
    n_seasons: int = 2000,
    n_matchdays: int = 34,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """squad: DataFrame mit player_id, position_2026 (22 Zeilen: 3/7/7/5).
    Gibt ein Array der Länge n_seasons mit simulierten Saison-Gesamtpunkten
    zurück (jeweils Summe der wöchentlich besten zulässigen Elf)."""
    rng = rng or np.random.default_rng()

    by_pos = {pos: squad[squad["position_2026"] == pos]["player_id"].tolist()
              for pos in ("GOALKEEPER", "DEFENDER", "MIDFIELDER", "FORWARD")}

    def draw(player_ids: list[str]) -> np.ndarray:
        # Form (n_seasons, n_matchdays, len(player_ids))
        out = np.empty((n_seasons, n_matchdays, len(player_ids)))
        for i, pid in enumerate(player_ids):
            samples = pools[pid].samples
            if len(samples) == 0:
                samples = np.array([0.0])
            out[:, :, i] = rng.choice(samples, size=(n_seasons, n_matchdays), replace=True)
        return out

    gk = draw(by_pos["GOALKEEPER"])
    df_ = draw(by_pos["DEFENDER"])
    md = draw(by_pos["MIDFIELDER"])
    fw = draw(by_pos["FORWARD"])

    gk_best = np.sort(gk, axis=-1)[..., ::-1][..., 0]  # bester Torwart je Woche
    df_sorted = np.sort(df_, axis=-1)[..., ::-1]
    md_sorted = np.sort(md, axis=-1)[..., ::-1]
    fw_sorted = np.sort(fw, axis=-1)[..., ::-1]

    best_per_week = np.full((n_seasons, n_matchdays), -np.inf)
    for a, b, c in FORMATIONS:
        total = (
            gk_best
            + df_sorted[..., :a].sum(axis=-1)
            + md_sorted[..., :b].sum(axis=-1)
            + fw_sorted[..., :c].sum(axis=-1)
        )
        best_per_week = np.maximum(best_per_week, total)

    return best_per_week.sum(axis=1)


def summarize(totals: np.ndarray) -> dict:
    return {
        "n": len(totals),
        "mean": float(np.mean(totals)),
        "median": float(np.median(totals)),
        "q10": float(np.quantile(totals, 0.10)),
        "q25": float(np.quantile(totals, 0.25)),
        "q75": float(np.quantile(totals, 0.75)),
        "min": float(np.min(totals)),
        "max": float(np.max(totals)),
    }
