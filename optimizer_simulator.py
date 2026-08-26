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

Zwei Korrekturen gegenüber der ersten Fassung, beide beim Aufbau eines
Kaders per lokaler Suche aufgefallen (die Suche hat gezielt genau diese
zwei Fehler ausgenutzt und dadurch einen scheinbar 500 Punkte besseren,
real aber schlechteren Kader gefunden):

1. **Liga-Filter beim Bootstrap.** `load_bootstrap_pools()` zog die
   Punkte-Historie ohne Liga-Einschränkung -- Zweit- und Drittligapunkte
   landeten dadurch ungewichtet im Sample eines Bundesliga-Kaders. Weil in
   den unteren Ligen deutlich leichter gepunktet wird (gemessen: Ransford
   Königsdörffer Ø 5,27 in Liga 2 gegen Ø 0,76 in Liga 1, Faktor 7), sahen
   Aufsteiger-Spieler massiv zu stark aus -- dieselbe Falle, die
   analysis_points_forecast.py für die Punkteprognose längst über die
   `aufgestiegen`-Dummy behandelt. Jetzt zählt nur Historie aus der
   Zielliga; wer dort zu wenige Spiele hat, fällt wie bisher auf den
   positionsgepoolten, auf die eigene Prognose skalierten Fallback zurück.
2. **Kein Blick in die Zukunft mehr bei der Aufstellung.** Die erste
   Fassung sortierte die bereits *realisierten* Punkte des Spieltags und
   nahm davon die beste Elf -- das unterstellt, man wüsste vor Anpfiff, wer
   punktet. Gemessener Effekt: rund 750-1000 Punkte zu viel pro Saison, und
   systematische Bevorzugung von Spielern mit hoher Streuung (deren
   Ausreißer-Spieltage sich nur mit Vorwissen abschöpfen ließen). Der
   Parameter `lineup` steuert das jetzt explizit, Voreinstellung ist die
   realistische Variante `"informiert"`.

`lineup`-Modi:

- `"informiert"` (Standard): modelliert den in 4.6 beschriebenen echten
  Hebel des Spiels -- weil bis zum jeweiligen Anpfiff umgestellt werden
  darf, kennt der Manager die veröffentlichten Aufstellungen und weiß, WER
  spielt, aber nicht, WIE er punktet. Simuliert als: erst Status ziehen
  (STARTER/BENCH/INACTIVE nach der historischen Häufigkeit des Spielers),
  dann die Elf nach dem *statusbedingten Erwartungswert* wählen, erst
  danach die Punkte realisieren.
- `"ex_ante"`: pessimistische Untergrenze, Aufstellung fix nach
  unbedingtem Erwartungswert, ganz ohne Spieltagsinformation.
- `"perfekte_vorsicht"`: die alte Fassung, nur noch als Obergrenze zum
  Vergleich -- nicht für Entscheidungen verwenden.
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
    # Statusaufteilung für den "informiert"-Modus (siehe Moduldocstring):
    # Wahrscheinlichkeit je Status und die zugehörigen Punkte-Samples. Leer,
    # wenn der Fallback-Pool benutzt wird -- dann gibt es keine echte eigene
    # Statushistorie, und der Modus behandelt den Spieler wie einen
    # Dauerstarter mit der Streuung des Fallbacks (konservativ, weil sein
    # Niveau ohnehin schon auf die Prognose skaliert wurde).
    status_p: dict[str, float] | None = None
    status_samples: dict[str, np.ndarray] | None = None


def load_bootstrap_pools(conn: sqlite3.Connection, player_positions: dict[str, str],
                          liga: int = 1) -> dict[str, PlayerBootstrapPool]:
    """Für jeden Spieler sein empirisches Punkte-je-Spiel-Sample. Bei zu
    wenig eigener Historie (Debütanten, Aufsteiger-Neuzugänge) Fallback auf
    positionsgepoolte Werte, multiplikativ auf die eigene Prognose skaliert
    (model_points_prediction), damit die Streuung realistisch bleibt, das
    Niveau aber zum Spieler passt.

    `liga` schränkt die Historie auf die Zielliga ein (Moduldocstring
    Punkt 1) -- ohne diesen Filter zählten Zweit-/Drittligapunkte wie
    Bundesligapunkte, was Aufsteiger-Spieler massiv überbewertet hat."""
    placeholders = ",".join("?" * len(FALLBACK_SEASONS))
    params = (*FALLBACK_SEASONS, liga)
    own_rows = pd.read_sql_query(
        f"""
        SELECT pm.player_id, pm.points, pm.status
        FROM kicker.player_match pm
        JOIN kicker.match m ON m.match_id = pm.match_id
        JOIN kicker.season s ON s.season_id = m.season_id
        WHERE s.jahr IN ({placeholders}) AND s.liga = ? AND m.state = 'FINISHED'
        """,
        conn, params=params,
    )
    pos_rows = pd.read_sql_query(
        f"""
        SELECT ps.position, pm.points, pm.status
        FROM kicker.player_match pm
        JOIN kicker.match m ON m.match_id = pm.match_id
        JOIN kicker.season s ON s.season_id = m.season_id
        JOIN kicker.player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
        WHERE s.jahr IN ({placeholders}) AND s.liga = ? AND m.state = 'FINISHED'
        """,
        conn, params=params,
    )
    predicted = pd.read_sql_query(
        "SELECT player_id, predicted_points FROM model_points_prediction WHERE season_id = 'se-k00012026'",
        conn,
    ).set_index("player_id")["predicted_points"].to_dict()

    own_by_player = {pid: g for pid, g in own_rows.groupby("player_id")}
    pos_pool = {pos: g["points"].to_numpy(dtype=float) for pos, g in pos_rows.groupby("position")}

    pools: dict[str, PlayerBootstrapPool] = {}
    for player_id, position in player_positions.items():
        own_g = own_by_player.get(player_id)
        own = own_g["points"].to_numpy(dtype=float) if own_g is not None else np.array([])
        if len(own) >= MIN_HISTORY:
            status_p, status_samples = {}, {}
            for st, sg in own_g.groupby("status"):
                status_p[st] = len(sg) / len(own_g)
                status_samples[st] = sg["points"].to_numpy(dtype=float)
            pools[player_id] = PlayerBootstrapPool(
                player_id, position, own, status_p=status_p, status_samples=status_samples
            )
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
    lineup: str = "informiert",
) -> np.ndarray:
    """squad: DataFrame mit player_id, position_2026 (22 Zeilen: 3/7/7/5).
    Gibt ein Array der Länge n_seasons mit simulierten Saison-Gesamtpunkten
    zurück. `lineup` steuert, wie viel der Manager beim Aufstellen weiß --
    siehe Moduldocstring; Voreinstellung "informiert" ist die realistische
    Variante, "perfekte_vorsicht" nur noch Obergrenze zum Vergleich."""
    if lineup not in ("informiert", "ex_ante", "perfekte_vorsicht"):
        raise ValueError(f"unbekannter lineup-Modus: {lineup}")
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

    def draw_informiert(player_ids: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Erst Status ziehen, dann Punkte daraus. Gibt (Punkte, bekannter
        Erwartungswert) zurück -- der Erwartungswert ist das, was der
        Manager vor Anpfiff sieht (er kennt die Aufstellung, nicht das
        Ergebnis), und nur danach wird die Elf gewählt."""
        pts = np.empty((n_seasons, n_matchdays, len(player_ids)))
        exp = np.empty((n_seasons, n_matchdays, len(player_ids)))
        for i, pid in enumerate(player_ids):
            p = pools[pid]
            if not p.status_p:
                # Fallback-Spieler ohne echte Statushistorie: Punkte wie
                # bisher ziehen, Erwartungswert ist der Sample-Mittelwert.
                s = p.samples if len(p.samples) else np.array([0.0])
                pts[:, :, i] = rng.choice(s, size=(n_seasons, n_matchdays), replace=True)
                exp[:, :, i] = float(s.mean())
                continue
            states = list(p.status_p)
            probs = np.array([p.status_p[s] for s in states], dtype=float)
            probs = probs / probs.sum()
            idx = rng.choice(len(states), size=(n_seasons, n_matchdays), p=probs)
            for k, st in enumerate(states):
                mask = idx == k
                if not mask.any():
                    continue
                s = p.status_samples[st]
                pts[:, :, i][mask] = rng.choice(s, size=int(mask.sum()), replace=True)
                exp[:, :, i][mask] = float(s.mean())
        return pts, exp

    if lineup == "perfekte_vorsicht":
        gk = draw(by_pos["GOALKEEPER"]); df_ = draw(by_pos["DEFENDER"])
        md = draw(by_pos["MIDFIELDER"]); fw = draw(by_pos["FORWARD"])
        rank = {"GOALKEEPER": gk, "DEFENDER": df_, "MIDFIELDER": md, "FORWARD": fw}
    elif lineup == "informiert":
        gk, gk_e = draw_informiert(by_pos["GOALKEEPER"])
        df_, df_e = draw_informiert(by_pos["DEFENDER"])
        md, md_e = draw_informiert(by_pos["MIDFIELDER"])
        fw, fw_e = draw_informiert(by_pos["FORWARD"])
        rank = {"GOALKEEPER": gk_e, "DEFENDER": df_e, "MIDFIELDER": md_e, "FORWARD": fw_e}
    else:  # ex_ante -- Reihenfolge fix nach unbedingtem Erwartungswert
        gk = draw(by_pos["GOALKEEPER"]); df_ = draw(by_pos["DEFENDER"])
        md = draw(by_pos["MIDFIELDER"]); fw = draw(by_pos["FORWARD"])
        rank = {}
        for pos, arr in (("GOALKEEPER", gk), ("DEFENDER", df_), ("MIDFIELDER", md), ("FORWARD", fw)):
            means = np.array([pools[p].samples.mean() if len(pools[p].samples) else 0.0
                              for p in by_pos[pos]])
            rank[pos] = np.broadcast_to(means, (n_seasons, n_matchdays, len(means)))

    # Sortiert wird nach `rank` (was der Manager weiß), summiert werden die
    # zugehörigen echten Punkte -- das ist der Kern der Korrektur.
    def by_rank(points: np.ndarray, ranking: np.ndarray) -> np.ndarray:
        order = np.argsort(ranking, axis=-1)[..., ::-1]
        return np.take_along_axis(points, order, axis=-1)

    gk_best = by_rank(gk, rank["GOALKEEPER"])[..., 0]
    df_sorted = by_rank(df_, rank["DEFENDER"])
    md_sorted = by_rank(md, rank["MIDFIELDER"])
    fw_sorted = by_rank(fw, rank["FORWARD"])

    # Auch die FORMATION wird vor Anpfiff gewählt, also nach dem, was der
    # Manager weiß (`rank`), nicht nach dem Ergebnis -- sonst bliebe über die
    # Formationswahl ein Rest Zukunftswissen im Modell.
    gk_r = by_rank(rank["GOALKEEPER"], rank["GOALKEEPER"])[..., 0]
    df_r = by_rank(rank["DEFENDER"], rank["DEFENDER"])
    md_r = by_rank(rank["MIDFIELDER"], rank["MIDFIELDER"])
    fw_r = by_rank(rank["FORWARD"], rank["FORWARD"])

    best_erwartet = np.full((n_seasons, n_matchdays), -np.inf)
    punkte_der_besten = np.zeros((n_seasons, n_matchdays))
    for a, b, c in FORMATIONS:
        erwartet = (
            gk_r
            + df_r[..., :a].sum(axis=-1)
            + md_r[..., :b].sum(axis=-1)
            + fw_r[..., :c].sum(axis=-1)
        )
        realisiert = (
            gk_best
            + df_sorted[..., :a].sum(axis=-1)
            + md_sorted[..., :b].sum(axis=-1)
            + fw_sorted[..., :c].sum(axis=-1)
        )
        besser = erwartet > best_erwartet
        best_erwartet = np.where(besser, erwartet, best_erwartet)
        punkte_der_besten = np.where(besser, realisiert, punkte_der_besten)

    return punkte_der_besten.sum(axis=1)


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
