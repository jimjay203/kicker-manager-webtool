"""Kader-Solver: verbindet manuell fixierte Spieler (Torwart-Trio, Talente,
eigene Klicks) mit einem MILP, das die restlichen Plätze unter Budget- und
Positionsvorgaben punktemaximal befüllt (PROJECT_CONTEXT.md 9.3 -- naive
Zielgröße, Startlösung für die Simulation, kein Selbstzweck).
"""
from __future__ import annotations

from collections import Counter

import pandas as pd
import pulp

DEFAULT_QUOTAS = {"GOALKEEPER": 3, "DEFENDER": 7, "MIDFIELDER": 7, "FORWARD": 5}


def solve_squad(
    pool: pd.DataFrame,
    budget: float,
    quotas: dict[str, int],
    locked_ids: set[str] | None = None,
    excluded_ids: set[str] | None = None,
    forbidden_sets: list[set[str]] | None = None,
    min_difference: int = 2,
    club_limit: int | None = None,
) -> dict:
    locked_ids = locked_ids or set()
    excluded_ids = excluded_ids or set()
    forbidden_sets = forbidden_sets or []

    usable = pool.dropna(subset=["predicted_points_2026", "market_value_2026", "position_2026"])
    usable = usable[usable["market_value_2026"] > 0]

    locked = usable[usable["player_id"].isin(locked_ids)]
    locked_cost = locked["market_value_2026"].sum()
    locked_by_pos = Counter(locked["position_2026"])

    remaining_quotas = {}
    for pos, q in quotas.items():
        rem = q - locked_by_pos.get(pos, 0)
        if rem < 0:
            return {"status": "Infeasible", "error": f"Mehr {pos}-Spieler fixiert als Kaderplätze ({locked_by_pos.get(pos,0)} > {q})"}
        remaining_quotas[pos] = rem

    free_pool = usable[
        ~usable["player_id"].isin(locked_ids) & ~usable["player_id"].isin(excluded_ids)
        & usable["position_2026"].isin([p for p, q in remaining_quotas.items() if q > 0])
    ].reset_index(drop=True)

    remaining_budget = budget - locked_cost
    if remaining_budget < 0:
        return {"status": "Infeasible", "error": "Fixierte Spieler sprengen bereits das Budget"}

    prob = pulp.LpProblem("kader", pulp.LpMaximize)
    x = {i: pulp.LpVariable(f"x_{i}", cat="Binary") for i in free_pool.index}

    prob += pulp.lpSum(x[i] * free_pool.loc[i, "predicted_points_2026"] for i in free_pool.index)
    prob += pulp.lpSum(x[i] * free_pool.loc[i, "market_value_2026"] for i in free_pool.index) <= remaining_budget

    for pos, quota in remaining_quotas.items():
        if quota <= 0:
            continue
        idx = free_pool.index[free_pool["position_2026"] == pos]
        prob += pulp.lpSum(x[i] for i in idx) == quota

    if club_limit is not None:
        for club, idx_group in free_pool.groupby("team_id_2026").groups.items():
            locked_from_club = (locked["team_id_2026"] == club).sum()
            prob += pulp.lpSum(x[i] for i in idx_group) <= max(club_limit - locked_from_club, 0)

    squad_size = sum(q for q in remaining_quotas.values() if q > 0)
    for prev in forbidden_sets:
        idx = free_pool.index[free_pool["player_id"].isin(prev)]
        if len(idx) and squad_size > 0:
            prob += pulp.lpSum(x[i] for i in idx) <= squad_size - min_difference

    status = prob.solve(pulp.PULP_CBC_CMD(msg=False))
    status_name = pulp.LpStatus[status]
    if status_name != "Optimal":
        return {"status": status_name, "error": "Keine zulässige Lösung mit diesen Vorgaben gefunden"}

    chosen = [i for i in free_pool.index if x[i].value() and x[i].value() > 0.5]
    optimized = free_pool.loc[chosen]
    full_squad = pd.concat([locked, optimized], ignore_index=True) if len(locked) else optimized

    return {
        "status": "Optimal",
        "squad": full_squad,
        "total_points": full_squad["predicted_points_2026"].sum(),
        "total_cost": full_squad["market_value_2026"].sum(),
        "player_ids": set(full_squad["player_id"]),
    }


def solve_alternatives(pool, budget, quotas, locked_ids=None, excluded_ids=None,
                        n_alternatives=3, min_difference=2, club_limit=None) -> list[dict]:
    solutions = []
    forbidden = []
    for _ in range(n_alternatives):
        result = solve_squad(pool, budget, quotas, locked_ids, excluded_ids, forbidden, min_difference, club_limit)
        if result["status"] != "Optimal":
            break
        solutions.append(result)
        forbidden.append(result["player_ids"])
    return solutions
