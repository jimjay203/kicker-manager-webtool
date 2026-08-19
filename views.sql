-- Kennzahlen als TEMP VIEWs (PROJECT_CONTEXT.md Abschnitt 8) -- eine
-- Definition in SQL, vom Backend nur gelesen. TEMP, nicht persistent: sie
-- lesen aus dem angehängten Schema "kicker" (siehe db.py), und eine
-- dauerhafte View über eine Datenbankgrenze hinweg würde die Datei, in der
-- sie gespeichert ist, für jeden künftigen eigenständigen Zugriff
-- unbenutzbar machen (SQLite prüft beim Öffnen alle gespeicherten Objekte).
-- Deshalb hier CREATE TEMP VIEW, neu angelegt bei jedem get_connection().

-- Punkte pro Million, je Spieler-Saison.
CREATE TEMP VIEW IF NOT EXISTS v_punkte_pro_million AS
SELECT ps.player_id, ps.season_id, s.liga, s.jahr,
       ps.rating_sum, ps.market_value,
       CASE WHEN ps.market_value > 0
            THEN ps.rating_sum * 1.0 / (ps.market_value / 1000000.0)
       END AS punkte_pro_million
FROM kicker.player_season ps
JOIN kicker.season s ON s.season_id = ps.season_id;

-- Einsatzsicherheit: Startelf-Quote und Einsatzquote (Startelf+Joker) je
-- Spieler-Saison. understat-Minuten nur für Liga 1 verfügbar (dort liegt
-- die kicker-seitige understat-Verknüpfung), fehlt für Liga 2/3 strukturell.
CREATE TEMP VIEW IF NOT EXISTS v_einsatzsicherheit AS
SELECT ps.player_id, ps.season_id, s.liga, s.jahr, s.matchdays,
       ps.starter, ps.joker,
       CASE WHEN s.matchdays > 0 THEN ps.starter * 1.0 / s.matchdays END AS startelf_quote,
       CASE WHEN s.matchdays > 0 THEN (ps.starter + ps.joker) * 1.0 / s.matchdays END AS einsatzquote,
       ups.time AS understat_minuten
FROM kicker.player_season ps
JOIN kicker.season s ON s.season_id = ps.season_id
LEFT JOIN kicker.xref_player xp ON xp.kicker_player_id = ps.player_id
LEFT JOIN kicker.understat_player_season ups
       ON ups.understat_player_id = xp.understat_player_id AND ups.season = s.jahr;

-- Ausfallgründe aus missed_info, klassifiziert in Verletzung / Sperre /
-- sportliche Aussortierung.
CREATE TEMP VIEW IF NOT EXISTS v_ausfallgruende AS
SELECT
  pm.player_id, m.season_id,
  SUM(CASE WHEN LOWER(pm.missed_info) LIKE '%sperre%'
          OR LOWER(pm.missed_info) LIKE '%gelbe karte%'
          OR LOWER(pm.missed_info) LIKE '%gelb-rot%'
          OR LOWER(pm.missed_info) LIKE '%rotsperre%'
          THEN 1 ELSE 0 END) AS sperre,
  SUM(CASE WHEN LOWER(pm.missed_info) NOT LIKE '%sperre%'
          AND LOWER(pm.missed_info) NOT LIKE '%gelbe karte%'
          AND LOWER(pm.missed_info) NOT LIKE '%gelb-rot%'
          AND (
            LOWER(pm.missed_info) LIKE '%riss%' OR LOWER(pm.missed_info) LIKE '%bruch%'
            OR LOWER(pm.missed_info) LIKE '%verletzung%' OR LOWER(pm.missed_info) LIKE '%-op%'
            OR LOWER(pm.missed_info) LIKE '%muskul%' OR LOWER(pm.missed_info) LIKE '%zerrung%'
            OR LOWER(pm.missed_info) LIKE '%prellung%' OR LOWER(pm.missed_info) LIKE '%reha%'
            OR LOWER(pm.missed_info) LIKE '%aufbautraining%' OR LOWER(pm.missed_info) LIKE '%probleme%'
            OR LOWER(pm.missed_info) LIKE '%krank%' OR LOWER(pm.missed_info) LIKE '%covid%'
            OR LOWER(pm.missed_info) LIKE '%adduktor%' OR LOWER(pm.missed_info) LIKE '%meniskus%'
            OR LOWER(pm.missed_info) LIKE '%sehne%' OR LOWER(pm.missed_info) LIKE '%band%'
            OR LOWER(pm.missed_info) LIKE '%knie%' OR LOWER(pm.missed_info) LIKE '%knöchel%'
            OR LOWER(pm.missed_info) LIKE '%schulter%' OR LOWER(pm.missed_info) LIKE '%rücken%'
            OR LOWER(pm.missed_info) LIKE '%wade%' OR LOWER(pm.missed_info) LIKE '%oberschenkel%'
            OR LOWER(pm.missed_info) LIKE '%fuß%'
          ) THEN 1 ELSE 0 END) AS verletzung,
  SUM(CASE WHEN pm.missed_info IS NOT NULL
          AND LOWER(pm.missed_info) NOT LIKE '%sperre%' AND LOWER(pm.missed_info) NOT LIKE '%gelbe karte%'
          AND LOWER(pm.missed_info) NOT LIKE '%gelb-rot%'
          AND LOWER(pm.missed_info) NOT LIKE '%riss%' AND LOWER(pm.missed_info) NOT LIKE '%bruch%'
          AND LOWER(pm.missed_info) NOT LIKE '%verletzung%' AND LOWER(pm.missed_info) NOT LIKE '%-op%'
          AND LOWER(pm.missed_info) NOT LIKE '%muskul%' AND LOWER(pm.missed_info) NOT LIKE '%zerrung%'
          AND LOWER(pm.missed_info) NOT LIKE '%prellung%' AND LOWER(pm.missed_info) NOT LIKE '%reha%'
          AND LOWER(pm.missed_info) NOT LIKE '%aufbautraining%' AND LOWER(pm.missed_info) NOT LIKE '%probleme%'
          AND LOWER(pm.missed_info) NOT LIKE '%krank%' AND LOWER(pm.missed_info) NOT LIKE '%covid%'
          AND LOWER(pm.missed_info) NOT LIKE '%adduktor%' AND LOWER(pm.missed_info) NOT LIKE '%meniskus%'
          AND LOWER(pm.missed_info) NOT LIKE '%sehne%' AND LOWER(pm.missed_info) NOT LIKE '%band%'
          AND LOWER(pm.missed_info) NOT LIKE '%knie%' AND LOWER(pm.missed_info) NOT LIKE '%knöchel%'
          AND LOWER(pm.missed_info) NOT LIKE '%schulter%' AND LOWER(pm.missed_info) NOT LIKE '%rücken%'
          AND LOWER(pm.missed_info) NOT LIKE '%wade%' AND LOWER(pm.missed_info) NOT LIKE '%oberschenkel%'
          AND LOWER(pm.missed_info) NOT LIKE '%fuß%'
          THEN 1 ELSE 0 END) AS sonstige
FROM kicker.player_match pm
JOIN kicker.match m ON m.match_id = pm.match_id
WHERE pm.missed_info IS NOT NULL
GROUP BY pm.player_id, m.season_id;

-- xG-Differenz (Tore minus xG) je kicker-Spieler und understat-Saison.
-- Nur Liga 1, nur wo eine Verknüpfung existiert.
CREATE TEMP VIEW IF NOT EXISTS v_xg_differenz AS
SELECT xp.kicker_player_id AS player_id, ups.season,
       ups.goals AS understat_goals, ups.xg AS understat_xg,
       (ups.goals - ups.xg) AS goals_above_xg,
       ups.assists AS understat_assists, ups.xa AS understat_xa,
       (ups.assists - ups.xa) AS assists_above_xa,
       xp.confidence AS xref_confidence
FROM kicker.xref_player xp
JOIN kicker.understat_player_season ups ON ups.understat_player_id = xp.understat_player_id;

-- Team-Ebene: Weiße-Westen-Quote, Tore, xGA, xpts-Differenz. Nur Liga 1
-- (understat-Abdeckung, siehe PROJECT_CONTEXT.md 3.5).
CREATE TEMP VIEW IF NOT EXISTS v_team_kennzahlen AS
SELECT xt.kicker_team_id AS team_id, utm.understat_team_id, um.season,
       COUNT(*) AS spiele,
       SUM(CASE WHEN utm.missed = 0 THEN 1 ELSE 0 END) AS weisse_westen,
       SUM(CASE WHEN utm.missed = 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS weisse_westen_quote,
       SUM(utm.scored) AS tore,
       SUM(utm.missed) AS gegentore,
       AVG(utm.xga) AS xga_schnitt,
       SUM(utm.pts) AS punkte_real,
       SUM(utm.xpts) AS xpts_summe,
       SUM(utm.pts) - SUM(utm.xpts) AS xpts_differenz
FROM kicker.understat_team_match utm
JOIN kicker.understat_match um ON um.understat_match_id = utm.understat_match_id
JOIN kicker.xref_team xt ON xt.understat_team_id = utm.understat_team_id
GROUP BY xt.kicker_team_id, utm.understat_team_id, um.season;

-- Normierte Punkte je Spieler-Saison -- dieselbe Regel-Korrektur wie
-- price_residuals.normalized_points/starter_bonus/assist_bonus (Startelf-Bonus
-- 2020 nur +2, Assist-Bonus 2020-2023 nur +1, PROJECT_CONTEXT.md 3.3), als
-- View, damit die Seite "Neulinge" saisonübergreifend vergleichen kann ohne
-- Python-Lauf. Dedupliziert Doppelzeilen (erste Mannschaft + Reserve im
-- selben Jahr) -- niedrigere Liga gewinnt, wie price_residuals es tut.
CREATE TEMP VIEW IF NOT EXISTS v_punkte_normiert AS
SELECT ps.player_id, ps.season_id, s.liga, s.jahr, ps.team_id, ps.position,
       ps.market_value, ps.herkunft,
       (COALESCE(ps.rating_sum,0) - COALESCE(ps.rating_starter,0) - COALESCE(ps.rating_assists,0))
         + COALESCE(ps.starter,0) * 4 + COALESCE(ps.assists,0) * 2 AS punkte_normiert
FROM kicker.player_season ps
JOIN kicker.season s ON s.season_id = ps.season_id
WHERE ps.season_id = (
  SELECT ps2.season_id FROM kicker.player_season ps2 JOIN kicker.season s2 ON s2.season_id = ps2.season_id
  WHERE ps2.player_id = ps.player_id AND s2.jahr = s.jahr
  ORDER BY s2.liga ASC LIMIT 1
);

-- Saisonübergänge (Saison N -> N+1), liga-unabhängig -- Grundlage der Seite
-- "Neulinge". gleicher_verein/aufgestiegen/abgestiegen sind Rohsignale;
-- welche Segment-Kombination als "Neuling" zählt wird im Router entschieden.
CREATE TEMP VIEW IF NOT EXISTS v_uebergaenge AS
SELECT
  a.player_id, a.season_id AS season_id_von, b.season_id AS season_id_nach,
  sa.liga AS liga_von, sa.jahr AS jahr_von, sb.liga AS liga_nach, sb.jahr AS jahr_nach,
  a.team_id AS team_id_von, b.team_id AS team_id_nach,
  b.position AS position, a.punkte_normiert AS punkte_von, b.punkte_normiert AS punkte_nach,
  b.market_value AS marktwert_nach,
  CASE WHEN a.team_id = b.team_id THEN 1 ELSE 0 END AS gleicher_verein,
  CASE WHEN sa.liga > sb.liga THEN 1 ELSE 0 END AS aufgestiegen,
  CASE WHEN sa.liga < sb.liga THEN 1 ELSE 0 END AS abgestiegen
FROM v_punkte_normiert a
JOIN kicker.season sa ON sa.season_id = a.season_id
JOIN v_punkte_normiert b ON b.player_id = a.player_id
JOIN kicker.season sb ON sb.season_id = b.season_id AND sb.jahr = sa.jahr + 1
WHERE a.team_id IS NOT NULL AND b.team_id IS NOT NULL;

-- Findet die tatsächliche Vorsaison eines Spielers, liga-unabhängig (ein
-- Join über gleiche Liga fände sie für Ligawechsler/Aufsteiger nie). Gleicher
-- Tie-Break wie v_punkte_normiert: bei zwei Zeilen im selben Jahr gewinnt die
-- niedrigere Liga.
CREATE TEMP VIEW IF NOT EXISTS v_vorsaison AS
SELECT ps.player_id, ps.season_id,
       (SELECT ps2.season_id FROM kicker.player_season ps2
        JOIN kicker.season s2 ON s2.season_id = ps2.season_id
        WHERE ps2.player_id = ps.player_id AND s2.jahr = s.jahr - 1
        ORDER BY s2.liga ASC LIMIT 1) AS vorsaison_season_id
FROM kicker.player_season ps JOIN kicker.season s ON s.season_id = ps.season_id;

-- Kaufliste: verbindet die Modell-Jobs (model_price_prediction/
-- model_points_prediction, planner.db) mit den deskriptiven Views oben. Eine
-- Definition -- Backend liest nur von hier, nie eigenes SQL parallel dazu.
--
-- Ausfallgründe, xG-Differenz und Einsatzsicherheit beziehen sich bewusst auf
-- die tatsächliche VORSAISON (liga-unabhängig über v_vorsaison) -- das ist
-- das Risikosignal für die Kaufentscheidung einer noch kaum gespielten
-- Zielsaison, nicht die (kaum aussagekräftige) laufende Saison selbst.
CREATE TEMP VIEW IF NOT EXISTS v_kaufliste AS
SELECT ps.player_id, ps.season_id, s.liga, s.jahr, ps.position, ps.team_id, t.name AS team_name,
       COALESCE(p.display_long_name, p.first_name || ' ' || p.last_name, p.display_name) AS name,
       CAST((julianday('now') - julianday(p.birthday)) / 365.25 AS INTEGER) AS age,
       ps.market_value,
       mpp.predicted_price, mpp.residual_pct,
       mppo.predicted_points, mppo.hat_vorsaison,
       CASE WHEN ps.market_value > 0 THEN mppo.predicted_points * 1.0 / (ps.market_value / 1000000.0) END AS punkte_pro_million,
       es.startelf_quote, es.einsatzquote,
       ag.verletzung, ag.sperre, ag.sonstige,
       xg.goals_above_xg,
       ps_vor.herkunft AS vorsaison_herkunft,
       ps_vor.source_fetched_at AS vorsaison_source_fetched_at
FROM kicker.player_season ps
JOIN kicker.season s ON s.season_id = ps.season_id
JOIN kicker.player p ON p.player_id = ps.player_id
LEFT JOIN kicker.team t ON t.team_id = ps.team_id
LEFT JOIN model_price_prediction mpp ON mpp.player_id = ps.player_id AND mpp.season_id = ps.season_id
LEFT JOIN model_points_prediction mppo ON mppo.player_id = ps.player_id AND mppo.season_id = ps.season_id
LEFT JOIN v_vorsaison vs ON vs.player_id = ps.player_id AND vs.season_id = ps.season_id
LEFT JOIN kicker.player_season ps_vor ON ps_vor.player_id = ps.player_id AND ps_vor.season_id = vs.vorsaison_season_id
LEFT JOIN v_ausfallgruende ag ON ag.player_id = ps.player_id AND ag.season_id = vs.vorsaison_season_id
LEFT JOIN v_xg_differenz xg ON xg.player_id = ps.player_id AND xg.season = s.jahr - 1
LEFT JOIN v_einsatzsicherheit es ON es.player_id = ps.player_id AND es.season_id = vs.vorsaison_season_id;
