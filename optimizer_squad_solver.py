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
    gk_trio_same_club: bool = False,
    position_budget: dict[str, float] | None = None,
) -> dict:
    """`gk_trio_same_club` erzwingt alle Torhüter aus einem Verein
    (Faustregel 'torwart_trio' in `kaderregel`: der Ersatzkeeper desselben
    Klubs spielt genau dann, wenn der eigene Stammkeeper ausfällt).

    Warum als Nebenbedingung statt das Trio von außen zu fixieren: wird das
    Trio vorab gesetzt, ist es vom Budget-Abgleich ausgenommen -- der Solver
    kann dann nicht mehr abwägen, ob die letzte Million im Tor oder im Feld
    mehr Punkte bringt. Real ist genau dadurch ein zu teures Trio im Kader
    gelandet, und ein handgetippter Sweep prüfte nur 5 der 18 möglichen
    Vereine. Als Nebenbedingung zählt der Solver alle Vereine selbst auf und
    entscheidet Trio und Feldbudget gemeinsam.

    `position_budget` schreibt einzelnen Positionen ihr Gesamtbudget exakt
    vor (z. B. {"DEFENDER": 15.0e6}). Gebraucht wird das für die
    Grenznutzen-Analyse: das Positionsbudget wird um den Optimalwert herum
    variiert und gemessen, wie viele Punkte eine zusätzliche Million dort
    bringt. Im Optimum müssen diese Wechselkurse über alle Positionen nah
    beieinander liegen (Äquimarginalprinzip) -- der überprüfbare Beleg,
    dass Punkte je Million über ALLE Positionen abgewogen wurde."""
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
        # Bei erzwungenem Torwart-Trio zählen die Torhüter NICHT gegen das
        # Vereinslimit: das Limit bildet das Klumpenrisiko aus Faustregel
        # 'vereinshaeufung_risiko' ab (Formkrise eines Vereins trifft mehrere
        # Kaderplätze gleichzeitig), aber von drei Torhütern eines Vereins
        # steht immer nur einer im Tor. Die drei sonst gegen das Limit zu
        # rechnen würde das Trio faktisch verbieten oder den Verein für
        # Feldspieler sperren -- beides wäre eine Nebenwirkung, keine
        # Absicht.
        limit_pool = free_pool[free_pool["position_2026"] != "GOALKEEPER"] if gk_trio_same_club else free_pool
        locked_fuer_limit = locked[locked["position_2026"] != "GOALKEEPER"] if (gk_trio_same_club and len(locked)) else locked
        for club, idx_group in limit_pool.groupby("team_id_2026").groups.items():
            locked_from_club = (locked_fuer_limit["team_id_2026"] == club).sum() if len(locked_fuer_limit) else 0
            prob += pulp.lpSum(x[i] for i in idx_group) <= max(club_limit - locked_from_club, 0)

    if gk_trio_same_club:
        # Binärvariable je Verein: genau einer ist der "Torwart-Verein", und
        # jeder gewählte Torhüter muss aus ihm stammen. Vereine mit weniger
        # als der geforderten Zahl Torhüter im Pool kommen gar nicht erst in
        # Frage -- sie können die Quote nicht erfüllen und würden das Modell
        # nur unlösbar machen.
        gk_pool = free_pool[free_pool["position_2026"] == "GOALKEEPER"]
        gk_quota = remaining_quotas.get("GOALKEEPER", 0)
        locked_gk_clubs = set(locked[locked["position_2026"] == "GOALKEEPER"]["team_id_2026"]) if len(locked) else set()
        if gk_quota > 0:
            zaehlung = gk_pool.groupby("team_id_2026").size()
            moegliche = [c for c, n in zaehlung.items() if n >= gk_quota]
            if locked_gk_clubs:
                # Schon fixierte Torhüter geben den Verein vor.
                if len(locked_gk_clubs) > 1:
                    return {"status": "Infeasible",
                            "error": "Fixierte Torhüter stammen aus mehreren Vereinen -- "
                                     "mit gk_trio_same_club nicht vereinbar"}
                moegliche = [c for c in moegliche if c in locked_gk_clubs]
            if not moegliche:
                return {"status": "Infeasible",
                        "error": f"Kein Verein stellt {gk_quota} Torhüter im Kandidatenpool"}
            y = {c: pulp.LpVariable(f"gkclub_{c}", cat="Binary") for c in moegliche}
            prob += pulp.lpSum(y.values()) == 1
            for c in moegliche:
                idx = gk_pool.index[gk_pool["team_id_2026"] == c]
                # Alle gk_quota Torhüter aus c, wenn y[c]=1; sonst keiner.
                prob += pulp.lpSum(x[i] for i in idx) == gk_quota * y[c]
            # Torhüter aus Vereinen, die gar nicht in Frage kommen, sperren.
            for i in gk_pool.index[~gk_pool["team_id_2026"].isin(moegliche)]:
                prob += x[i] == 0

    if position_budget:
        for pos, betrag in position_budget.items():
            idx = free_pool.index[free_pool["position_2026"] == pos]
            locked_kosten = locked[locked["position_2026"] == pos]["market_value_2026"].sum() if len(locked) else 0
            prob += pulp.lpSum(x[i] * free_pool.loc[i, "market_value_2026"] for i in idx) == betrag - locked_kosten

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
