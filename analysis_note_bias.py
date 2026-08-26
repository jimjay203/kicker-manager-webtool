#!/usr/bin/env python3
"""Note-Bias -- was belohnt die kicker-Note wirklich? (PROJECT_CONTEXT.md 9.5)

Kernbefund (Vorprüfung, siehe PROJECT_CONTEXT.md 9.5): die kicker-Note
belohnt sichtbares ERGEBNIS (Tore, Weiße Weste) deutlich stärker als die
zugrundeliegende PROZESSQUALITÄT (xG, Tacklingquote, Paraden) -- und dieser
Effekt ist bei Angreifern am stärksten. Weil Torausbeute über xG
saisonübergreifend NICHT reproduzierbar ist (r=0,03, siehe frühere Analyse),
ist das ein ausnutzbarer Fehler in der Note-basierten Reputation: Spieler
mit hoher Prozessqualität, aber (noch) nicht passender Ausbeute, werden
gerade benachteiligt.

Dieses Skript fittet drei Domain-Modelle (Note ~ Prozessmerkmale, log-log
für nichts hier, einfache OLS reicht -- Notenskala ist linear 1,0-6,0) und
schreibt das Residuum (Prozess-Note minus tatsächlicher Note) je Spieler:

- Angriff/Mittelfeld/Abwehr (attackierende Prozessdaten): understat
  Spielzeilen (v_us_spiel_vs_kicker), Note ~ xG + xA + Minuten, je Position
  getrennt (der Bias-Effekt ist positionsabhängig unterschiedlich stark).
- Abwehr (defensive Prozessdaten): LigaInsider-Rankings (Tacklingquote,
  geklärte Bälle, Balleroberungen, abgefangene Bälle, Luftkampfquote, alle
  auf 90 Minuten normiert wo verfügbar), verknüpft über
  ligainsider.xref_player (ligainsider_ranking_ingest.py --match).
  Abwehrspieler bekommen dadurch ZWEI Domain-Zeilen (Angriffsbeteiligung UND
  Defensivarbeit) -- beide werden geschrieben, keine Priorisierung.
- Torwart: LigaInsider-Rankings (Weiße-Weste-Quote, Paraden/90, abgewehrte
  Elfmeter-Quote, vereitelte Großchancen-Quote, Strafraumbeherrschung).

Rein deskriptiv, wie die bereits vorhandenen Analyseskripte
(analysis_price_residuals.py) -- keine ML-Bibliothek nötig, np.linalg.lstsq
reicht für eine transparente OLS. Schreibt nach planner.db
(model_note_bias) und exports/note_bias_2026.csv.

Batch-Job, separat ausführen:
    python3 analysis_note_bias.py
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import db

EXPORTS_DIR = Path(__file__).parent / "exports"

MIN_SPIELE_ANGRIFF = 5   # Mindest-Spielzeilen (>=25 Min) für einen stabilen Saisondurchschnitt
MIN_SPIELE_ABWEHR = 5    # dito, aus ranking.einsaetze


# --------------------------------------------------------------------------
# Domain A: Angriff/Mittelfeld/Abwehr -- understat-Prozessdaten je Spiel
# --------------------------------------------------------------------------

ANGRIFF_POSITIONEN = ["FORWARD", "MIDFIELDER", "DEFENDER"]


def load_understat_spielzeilen(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query(
        """
        SELECT vk.player_id, s.jahr, ps.position, vk.grade, vk.goals, vk.xg,
               vk.assists, vk.xa, vk.understat_minuten AS minuten
        FROM v_us_spiel_vs_kicker vk
        JOIN kicker.match m ON m.match_id = vk.match_id
        JOIN kicker.season s ON s.season_id = m.season_id AND s.liga = 1
        JOIN kicker.player_season ps ON ps.player_id = vk.player_id AND ps.season_id = m.season_id
        WHERE vk.grade IS NOT NULL AND vk.understat_minuten >= 25
          AND ps.position IN ('FORWARD', 'MIDFIELDER', 'DEFENDER')
        """,
        conn,
    )


def fit_ols(y: np.ndarray, X: np.ndarray, feature_names: list[str]) -> dict:
    coef, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ coef
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return {"ok": True, "n": len(y), "coef": coef, "r2": r2, "feature_names": feature_names}


def fit_angriff_modell(zeilen: pd.DataFrame, position: str) -> dict:
    """Note ~ xG + xA + Minuten, nur Prozessdaten -- Note = -grade (kicker:
    niedrigere grade = bessere Note, hier gedreht, damit höher = besser)."""
    sub = zeilen[zeilen["position"] == position]
    if len(sub) < 100:
        return {"ok": False, "n": len(sub)}
    y = -sub["grade"].to_numpy(dtype=float)
    X = np.column_stack([
        np.ones(len(sub)), sub["xg"].to_numpy(dtype=float),
        sub["xa"].to_numpy(dtype=float), sub["minuten"].to_numpy(dtype=float),
    ])
    return fit_ols(y, X, ["const", "xg", "xa", "minuten"])


def saison_durchschnitt_angriff(zeilen: pd.DataFrame, jahr: int) -> pd.DataFrame:
    sub = zeilen[zeilen["jahr"] == jahr]
    agg = sub.groupby(["player_id", "position"]).agg(
        n=("grade", "size"), avg_grade=("grade", "mean"),
        avg_xg=("xg", "mean"), avg_xa=("xa", "mean"), avg_minuten=("minuten", "mean"),
    ).reset_index()
    return agg[agg["n"] >= MIN_SPIELE_ANGRIFF]


def predict_angriff(agg: pd.DataFrame, modelle: dict[str, dict]) -> pd.DataFrame:
    rows = []
    for _, r in agg.iterrows():
        m = modelle.get(r["position"])
        if not m or not m["ok"]:
            continue
        x = np.array([1.0, r["avg_xg"], r["avg_xa"], r["avg_minuten"]])
        predicted = float(x @ m["coef"])
        actual = -float(r["avg_grade"])
        rows.append({
            # position_modell: welches der drei Positions-Modelle (FORWARD/
            # MIDFIELDER/DEFENDER) gerechnet hat -- bewusst NICHT "position"
            # genannt, das würde beim Merge mit load_spielerinfo() (die
            # ebenfalls eine "position"-Spalte hat, die kicker-2026-Position)
            # kollidieren und pandas zu stillen position_x/position_y-Spalten
            # zwingen (real passiert, beim Bauen gefunden).
            "player_id": r["player_id"], "domain": "angriff_mittelfeld", "position_modell": r["position"],
            "predicted_note": predicted, "actual_note": actual, "residual": predicted - actual,
            "model_r2": m["r2"],
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Domain B/C: Abwehr/Torwart -- LigaInsider-Ranking-Prozessdaten je Saison
# --------------------------------------------------------------------------

# kategorie -> (metrik_spalte, ergebnis_spaltenname). "quote"/"schnitt_pro_90_minuten"
# tauchen in mehreren Kategorien mit demselben Namen auf (verifiziert beim
# Bauen) -- deshalb hier explizit auf einen eindeutigen Zielnamen gemappt,
# nicht die Roh-metrik_spalte direkt als Feature-Name verwendet.
ABWEHR_FEATURES = {
    "tacklingquote": ("quote", "tacklingquote"),
    "geklaerte-baelle": ("schnitt_pro_90_minuten", "geklaerte_baelle_pro90"),
    "balleroberungen": ("schnitt_pro_90_minuten", "balleroberungen_pro90"),
    "abgefangene-baelle": ("schnitt_pro_90_minuten", "abgefangene_baelle_pro90"),
    "luftkampfquote": ("quote", "luftkampfquote"),
}
TORWART_FEATURES = {
    "paraden": ("schnitt_pro_90_minuten", "paraden_pro90"),
    "abgewehrte-elfmeter": ("quote", "elfmeterquote"),
    "grosschancen-pariert": ("quote", "grosschancen_pariert_quote"),
    "strafraumbeherrschung": ("quote", "strafraumbeherrschung_quote"),
}
# weisse-weste hat keine "quote"-Spalte in der Quelle (nur die rohe Anzahl)
# -- Quote selbst berechnet (weisse_weste / einsaetze), daher separat.


def load_ranking_wide(conn: sqlite3.Connection, kategorien: dict[str, tuple[str, str]]) -> pd.DataFrame:
    """Pivotiert die EAV-Ranking-Tabelle (schema_ligainsider.sql) für die
    übergebenen Kategorien in eine Wide-Tabelle je (player_id, jahr).
    ranking.saison '2024-2025' entspricht kicker jahr=2024 (Startjahr der
    Saison, wie understat_match.season) -- beim Bauen als echte Falle
    gefunden (falsche Zuordnung ergab sichtbar schlechtere Matchraten UND
    ein falsches Vorzeichen bei Weiße-Weste-Note-Korrelation), hier über
    CAST(SUBSTR(saison,1,4)) korrekt aufgelöst."""
    placeholders = ",".join("?" for _ in kategorien)
    df = pd.read_sql_query(
        f"""
        SELECT xp.player_id, CAST(SUBSTR(r.saison, 1, 4) AS INTEGER) AS jahr,
               r.kategorie, r.metrik_spalte, r.metrik_wert, r.einsaetze
        FROM ligainsider.ranking r
        JOIN ligainsider.xref_player xp ON xp.quelle = 'ligainsider' AND xp.externe_id = r.player_extern
        WHERE r.liga = 1 AND r.kategorie IN ({placeholders}) AND r.einsaetze >= {MIN_SPIELE_ABWEHR}
        """,
        conn, params=list(kategorien),
    )
    if df.empty:
        return df
    wide = None
    for kategorie, (spalte, zielname) in kategorien.items():
        sub = df[(df["kategorie"] == kategorie) & (df["metrik_spalte"] == spalte)]
        sub = sub[["player_id", "jahr", "metrik_wert"]].rename(columns={"metrik_wert": zielname})
        wide = sub if wide is None else wide.merge(sub, on=["player_id", "jahr"], how="outer")
    return wide


def load_weisse_weste_quote(conn: sqlite3.Connection) -> pd.DataFrame:
    df = pd.read_sql_query(
        """
        SELECT xp.player_id, CAST(SUBSTR(r.saison, 1, 4) AS INTEGER) AS jahr,
               r.metrik_wert AS weisse_weste, r.einsaetze
        FROM ligainsider.ranking r
        JOIN ligainsider.xref_player xp ON xp.quelle = 'ligainsider' AND xp.externe_id = r.player_extern
        WHERE r.liga = 1 AND r.kategorie = 'weisse-weste' AND r.einsaetze >= ?
        """,
        conn, params=(MIN_SPIELE_ABWEHR,),
    )
    if df.empty:
        return df
    df["weisse_weste_quote"] = df["weisse_weste"] / df["einsaetze"]
    return df[["player_id", "jahr", "weisse_weste_quote"]]


def load_avg_grade(conn: sqlite3.Connection, position: str) -> pd.DataFrame:
    return pd.read_sql_query(
        """
        SELECT pm.player_id, s.jahr, AVG(pm.grade) AS avg_grade, COUNT(*) AS n
        FROM kicker.player_match pm
        JOIN kicker.match m ON m.match_id = pm.match_id
        JOIN kicker.season s ON s.season_id = m.season_id AND s.liga = 1
        JOIN kicker.player_season ps ON ps.player_id = pm.player_id AND ps.season_id = m.season_id
        WHERE pm.grade IS NOT NULL AND ps.position = ?
        GROUP BY pm.player_id, s.jahr
        HAVING n >= 5
        """,
        conn, params=(position,),
    )


def fit_und_prognose(training: pd.DataFrame, feature_cols: list[str], domain: str) -> tuple[dict, pd.DataFrame]:
    """Fittet Note ~ Features (gepoolt über alle Saisons) und liefert direkt
    die Prognose für jahr=2025 (Vorsaison-Basis 26/27) mit zurück -- kleinere
    Stichprobe als Domain A, deshalb kein Sinn, Fit und Prognose wie oben
    strikt zu trennen."""
    fit_data = training.dropna(subset=feature_cols + ["avg_grade"])
    if len(fit_data) < 30:
        return {"ok": False, "n": len(fit_data)}, pd.DataFrame()

    y = -fit_data["avg_grade"].to_numpy(dtype=float)
    X = np.column_stack([np.ones(len(fit_data))] + [fit_data[c].to_numpy(dtype=float) for c in feature_cols])
    modell = fit_ols(y, X, ["const"] + feature_cols)

    ziel = training[(training["jahr"] == 2025)].dropna(subset=feature_cols)
    rows = []
    for _, r in ziel.iterrows():
        x = np.array([1.0] + [r[c] for c in feature_cols])
        predicted = float(x @ modell["coef"])
        actual = -float(r["avg_grade"]) if pd.notna(r.get("avg_grade")) else None
        if actual is None:
            continue
        rows.append({
            "player_id": r["player_id"], "domain": domain,
            "predicted_note": predicted, "actual_note": actual, "residual": predicted - actual,
            "model_r2": modell["r2"],
        })
    return modell, pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Zusammenführen, Export
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# Domain D: Spielebene -- offensive UND defensive Prozessdaten je SPIEL
# --------------------------------------------------------------------------
#
# Warum diese vierte Domain die drei oberen ablöst, wo sie verfügbar ist:
# die Domains A-C mussten die Defensivarbeit aus `ligainsider.ranking`
# nehmen, das nur SAISON-Aggregate kennt -- die offensiven understat-Daten
# liegen dagegen je Spiel vor. Beides ließ sich deshalb nur auf der gröberen
# Saisonebene zusammenführen. Seit `ligainsider_spielerdaten_ingest.py` die
# Spieltagswerte in `spieler_spieltag` schreibt, geht das auf Spielebene.
#
# Der Unterschied ist nicht kosmetisch: auf Saisonebene sah es so aus, als
# wären 54 % der Notenlücke zwischen Innenverteidigern und Außenverteidigern
# nur eine Lücke in den Merkmalen. Auf Spielebene (12.625 statt 700 Zeilen)
# sind es 34 % -- Saisonmittelwerte glätten genau die Spiel-zu-Spiel-
# Schwankung weg, an der sich der Zusammenhang zwischen Defensivarbeit und
# Note überhaupt zeigt, und schreiben der Defensivarbeit dadurch zu viel
# Erklärungskraft zu.

QUOTEN_METRIKEN = ["passquote", "zweikampfquote", "luftkampfquote", "tacklingquote",
                    "erfolgreiche_dribblings", "schussgenauigkeit"]
ZAEHL_METRIKEN = ["geklaerte_baelle", "abgefangene_baelle", "balleroberungen", "ballverluste",
                   "fouls", "geblockte_baelle", "torschussvorlagen", "grosschancen_kreiert",
                   "torschuesse", "error"]
OFFENSIV_MERKMALE = ["goals", "assists", "xg", "xa", "shots", "key_passes",
                      "xgchain", "xgbuildup", "minuten", "tordiff", "heim"]


def load_spielebene(conn: sqlite3.Connection) -> pd.DataFrame:
    """kicker-Note + understat-Offensive + LigaInsider-Defensive, je Spiel."""
    li = pd.read_sql_query(
        """
        SELECT xp.player_id, CAST(SUBSTR(s.saison, 1, 4) AS INTEGER) AS jahr, s.spieltag,
               s.metrik, s.quote, s.nenner, s.wert, s.position AS li_pos_spiel
        FROM ligainsider.spieler_spieltag s
        JOIN ligainsider.xref_player xp
          ON xp.externe_id = s.player_extern AND xp.quelle = 'ligainsider'
        WHERE s.liga = 1
        """,
        conn,
    )
    if li.empty:
        return li
    li["v"] = li["quote"].fillna(li["wert"])
    wide = li.pivot_table(index=["player_id", "jahr", "spieltag"], columns="metrik",
                          values="v", aggfunc="first")
    wide.columns = [f"li_{c.replace('-', '_')}" for c in wide.columns]
    mengen = li[li["nenner"].notna()].pivot_table(
        index=["player_id", "jahr", "spieltag"], columns="metrik", values="nenner", aggfunc="first")
    mengen.columns = [f"n_{c.replace('-', '_')}" for c in mengen.columns]
    pos = li.dropna(subset=["li_pos_spiel"]).groupby(
        ["player_id", "jahr", "spieltag"])["li_pos_spiel"].first()
    wide = wide.join(mengen).join(pos).reset_index()

    kick = pd.read_sql_query(
        """
        SELECT vk.player_id, s.jahr, m.matchday AS spieltag, ps.position,
               vk.grade, vk.xg, vk.xa, vk.shots, vk.key_passes, vk.xgchain, vk.xgbuildup,
               vk.understat_minuten AS minuten, pm.goals, pm.assists,
               CASE WHEN m.home_team_id = ps.team_id THEN m.home_score - m.guest_score
                    ELSE m.guest_score - m.home_score END AS tordiff,
               CASE WHEN m.home_team_id = ps.team_id THEN 1 ELSE 0 END AS heim
        FROM v_us_spiel_vs_kicker vk
        JOIN kicker.player_match pm ON pm.player_id = vk.player_id AND pm.match_id = vk.match_id
        JOIN kicker.match m ON m.match_id = vk.match_id
        JOIN kicker.season s ON s.season_id = m.season_id AND s.liga = 1
        JOIN kicker.player_season ps ON ps.player_id = vk.player_id AND ps.season_id = m.season_id
        WHERE vk.grade IS NOT NULL AND vk.status = 'STARTER' AND vk.understat_minuten >= 25
          AND ps.position IN ('DEFENDER', 'MIDFIELDER', 'FORWARD')
        """,
        conn,
    )
    d = kick.merge(wide, on=["player_id", "jahr", "spieltag"], how="inner")
    # Quoten in absolute erfolgreiche Aktionen umrechnen: eine Zweikampfquote
    # von 100 % aus 1/1 ist etwas anderes als aus 12/12, und ein fehlender
    # Wert heißt "keine Aktion" (= 0), nicht "0 % Erfolg".
    for q in QUOTEN_METRIKEN:
        d[f"erf_{q}"] = (d.get(f"li_{q}", pd.Series(dtype=float)).fillna(0) / 100.0) * \
                        d.get(f"n_{q}", pd.Series(dtype=float)).fillna(0)
        d[f"vol_{q}"] = d.get(f"n_{q}", pd.Series(dtype=float)).fillna(0)
    for z in ZAEHL_METRIKEN:
        d[f"z_{z}"] = d.get(f"li_{z}", pd.Series(dtype=float)).fillna(0)
    return d.dropna(subset=OFFENSIV_MERKMALE)


def fit_spielebene(d: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Note ~ Offensive + Defensive + Teamergebnis + Position, je Spiel.
    Das Teamergebnis MUSS mit hinein: ohne diese Kontrolle misst man nur,
    wer in einer guten Mannschaft spielt."""
    if len(d) < 500:
        return {"ok": False, "n": len(d)}, pd.DataFrame()
    cols = OFFENSIV_MERKMALE + \
        [f"erf_{q}" for q in QUOTEN_METRIKEN] + [f"vol_{q}" for q in QUOTEN_METRIKEN] + \
        [f"z_{z}" for z in ZAEHL_METRIKEN]
    # ACHTUNG Einheit: die anderen Domains fitten auf der ROHEN grade-Skala
    # (100 = Note 1,0 ... 600 = Note 6,0), und `punkte_je_residuum()` in
    # analysis_gesamteinschaetzung.py rechnet mit genau dieser Einheit
    # (0,04 Punkte je grade-Schritt). Würde hier auf Note-Skala (grade/100)
    # gefittet, wären die Residuen um Faktor 100 zu klein und die
    # Note-Korrektur praktisch wirkungslos -- beim Bauen genau so passiert
    # (Korrekturen von ±0,5 statt ±50 Punkten).
    y = -d["grade"].to_numpy(dtype=float)
    X = [np.ones(len(d))] + [d[c].to_numpy(dtype=float) for c in cols]
    for p in ("MIDFIELDER", "FORWARD"):
        X.append((d["position"] == p).to_numpy(dtype=float))
    X = np.column_stack(X)
    modell = fit_ols(y, X, ["const"] + cols + ["pos_MID", "pos_FOR"])
    d = d.assign(residual_spiel=y - (X @ modell["coef"]))
    # Je Spieler über die ZIELSAISON-Vorsaison mitteln -- dieselbe Basis wie
    # die anderen Domains (Prognose 2026 aus den 2025er Daten).
    ziel = d[d["jahr"] == 2025]
    agg = ziel.groupby("player_id").agg(
        n=("residual_spiel", "size"),
        residual=("residual_spiel", "mean"),
        actual_note=("grade", lambda g: -g.mean()),   # rohe grade-Einheit, siehe oben
    ).reset_index()
    agg = agg[agg["n"] >= MIN_SPIELE_ANGRIFF]
    agg["domain"] = "spielebene"
    agg["predicted_note"] = agg["actual_note"] + agg["residual"]
    agg["model_r2"] = modell["r2"]
    return modell, agg


def load_spielerinfo(conn: sqlite3.Connection) -> pd.DataFrame:
    """Name/Team/Marktwert 2026 -- für den CSV-Export, nicht fürs Modell."""
    return pd.read_sql_query(
        """
        SELECT ps.player_id, COALESCE(p.display_long_name, p.display_name) AS name,
               t.name AS team, ps.position, ps.market_value
        FROM kicker.player_season ps
        JOIN kicker.season s ON s.season_id = ps.season_id AND s.jahr = 2026 AND s.liga = 1
        JOIN kicker.player p ON p.player_id = ps.player_id
        LEFT JOIN kicker.team t ON t.team_id = ps.team_id
        """,
        conn,
    )


def write_to_planner_db(ergebnisse: pd.DataFrame) -> None:
    now = datetime.now(timezone.utc).isoformat()
    season_id = "se-k00012026"
    rows = [
        (r["player_id"], season_id, r["domain"], float(r["predicted_note"]), float(r["actual_note"]),
         float(r["residual"]), float(r["model_r2"]) if pd.notna(r["model_r2"]) else None, now)
        for _, r in ergebnisse.iterrows()
    ]
    conn = db.get_connection()
    conn.executemany(
        """
        INSERT INTO model_note_bias
            (player_id, season_id, domain, predicted_note, actual_note, residual, model_r2, computed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (player_id, season_id, domain) DO UPDATE SET
            predicted_note = excluded.predicted_note,
            actual_note = excluded.actual_note,
            residual = excluded.residual,
            model_r2 = excluded.model_r2,
            computed_at = excluded.computed_at
        """,
        rows,
    )
    conn.commit()
    conn.close()
    print(f"{len(rows)} Zeilen nach model_note_bias (planner.db) geschrieben.")


def main() -> None:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.get_connection()

    print("=== Domain: Angriff/Mittelfeld/Abwehr (understat-Prozessdaten) ===")
    zeilen = load_understat_spielzeilen(conn)
    modelle_angriff = {}
    for pos in ANGRIFF_POSITIONEN:
        m = fit_angriff_modell(zeilen, pos)
        modelle_angriff[pos] = m
        if m["ok"]:
            print(f"  {pos:12s} n={m['n']:6d}  R^2={m['r2']:.3f}  " + " ".join(
                f"{n}={c:+.2f}" for n, c in zip(m["feature_names"], m["coef"])))
        else:
            print(f"  {pos:12s} zu wenig Daten (n={m['n']})")
    agg = saison_durchschnitt_angriff(zeilen, 2025)
    ergebnis_a = predict_angriff(agg, modelle_angriff)
    print(f"  -> {len(ergebnis_a)} Spieler-Prognosen (Saison 2025)")

    print("\n=== Domain: Abwehr (LigaInsider-Rankings) ===")
    abwehr_wide = load_ranking_wide(conn, ABWEHR_FEATURES)
    abwehr_grade = load_avg_grade(conn, "DEFENDER")
    abwehr_training = abwehr_wide.merge(abwehr_grade[["player_id", "jahr", "avg_grade"]], on=["player_id", "jahr"], how="inner") if not abwehr_wide.empty else pd.DataFrame()
    abwehr_cols = [z for _, z in ABWEHR_FEATURES.values()]
    modell_abwehr, ergebnis_b = fit_und_prognose(abwehr_training, abwehr_cols, "abwehr") if not abwehr_training.empty else ({"ok": False, "n": 0}, pd.DataFrame())
    if modell_abwehr["ok"]:
        print(f"  n={modell_abwehr['n']:6d}  R^2={modell_abwehr['r2']:.3f}  " + " ".join(
            f"{n}={c:+.2f}" for n, c in zip(modell_abwehr["feature_names"], modell_abwehr["coef"])))
    else:
        print(f"  zu wenig Daten (n={modell_abwehr['n']})")
    print(f"  -> {len(ergebnis_b)} Spieler-Prognosen (Saison 2025)")

    print("\n=== Domain: Torwart (LigaInsider-Rankings) ===")
    tw_wide = load_ranking_wide(conn, TORWART_FEATURES)
    tw_ww = load_weisse_weste_quote(conn)
    tw_wide = tw_wide.merge(tw_ww, on=["player_id", "jahr"], how="outer") if not tw_wide.empty else tw_ww
    tw_grade = load_avg_grade(conn, "GOALKEEPER")
    tw_training = tw_wide.merge(tw_grade[["player_id", "jahr", "avg_grade"]], on=["player_id", "jahr"], how="inner") if not tw_wide.empty else pd.DataFrame()
    tw_cols = [z for _, z in TORWART_FEATURES.values()] + ["weisse_weste_quote"]
    modell_tw, ergebnis_c = fit_und_prognose(tw_training, tw_cols, "torwart") if not tw_training.empty else ({"ok": False, "n": 0}, pd.DataFrame())
    if modell_tw["ok"]:
        print(f"  n={modell_tw['n']:6d}  R^2={modell_tw['r2']:.3f}  " + " ".join(
            f"{n}={c:+.2f}" for n, c in zip(modell_tw["feature_names"], modell_tw["coef"])))
    else:
        print(f"  zu wenig Daten (n={modell_tw['n']})")
    print(f"  -> {len(ergebnis_c)} Spieler-Prognosen (Saison 2025)")

    print("\n=== Domain: Spielebene (understat + LigaInsider je SPIEL) ===")
    sp = load_spielebene(conn)
    if sp.empty:
        modell_sp, ergebnis_d = {"ok": False, "n": 0}, pd.DataFrame()
        print("  keine Spieltagsdaten -- ligainsider_spielerdaten_ingest.py laufen lassen")
    else:
        modell_sp, ergebnis_d = fit_spielebene(sp)
        if modell_sp["ok"]:
            print(f"  n={modell_sp['n']:6d} Spielzeilen, {sp['player_id'].nunique()} Spieler, "
                  f"R^2={modell_sp['r2']:.3f}")
        else:
            print(f"  zu wenig Daten (n={modell_sp['n']})")
    print(f"  -> {len(ergebnis_d)} Spieler-Prognosen (Saison 2025)")

    alle = pd.concat([ergebnis_a, ergebnis_b, ergebnis_c, ergebnis_d], ignore_index=True)
    if alle.empty:
        print("\nKeine Ergebnisse -- Abbruch.")
        conn.close()
        return

    info = load_spielerinfo(conn)
    export = alle.merge(info, on="player_id", how="left")
    export["residual_pro_million"] = export.apply(
        lambda r: r["residual"] / (r["market_value"] / 1_000_000.0) if pd.notna(r["market_value"]) and r["market_value"] > 0 else None,
        axis=1,
    )
    export = export.sort_values("residual", ascending=False)
    export.to_csv(EXPORTS_DIR / "note_bias_2026.csv", index=False)
    write_to_planner_db(alle)
    print(f"\n{len(export)} Spieler gesamt -> exports/note_bias_2026.csv")

    # Top-Kandidaten je Domain getrennt ausgeben, nicht in einer gemeinsamen
    # Liste gemischt -- die drei Modelle haben deutlich unterschiedliches R²
    # (Angriff/Mittelfeld 0,2-0,3, Abwehr nur ~0,07, Torwart ~0,28), ein
    # Residuum ist deshalb nicht domänenübergreifend direkt vergleichbar
    # (ein großes Residuum aus dem schwächeren Abwehr-Modell ist eher Rauschen
    # als eines aus dem saubereren Angriffsmodell).
    print("\nTop 5 unterbewertet je Domain (Prozess sagt bessere Note voraus als vergeben):")
    # angriff_mittelfeld hat je Position (FORWARD/MIDFIELDER/DEFENDER) ein
    # EIGENES Modell mit eigenem R^2 -- deshalb hier zusätzlich nach position
    # aufgeschlüsselt, nicht ein einzelnes R^2 für die ganze Domain behauptet
    # (das war ein echter Fehler im ersten Entwurf dieses Prints).
    for domain in ("angriff_mittelfeld", "abwehr", "torwart"):
        sub = export[(export["domain"] == domain) & export["market_value"].notna()]
        if sub.empty:
            continue
        print(f"  -- {domain} --")
        gruppen = sub.groupby("position_modell") if domain == "angriff_mittelfeld" else [(None, sub)]
        for pos, g in gruppen:
            label = f" [{pos}]" if pos else ""
            r2 = g["model_r2"].iloc[0]
            print(f"     R^2={r2:.3f}{label}")
            for _, r in g.sort_values("residual", ascending=False).head(5).iterrows():
                print(f"       {str(r['name'])[:26]:26s} {str(r['team'] or '')[:18]:18s} "
                      f"{(r['market_value'] or 0)/1e6:5.1f} Mio  Residuum {r['residual']:+.2f}")

    conn.close()


if __name__ == "__main__":
    main()
