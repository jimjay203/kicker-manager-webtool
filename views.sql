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
