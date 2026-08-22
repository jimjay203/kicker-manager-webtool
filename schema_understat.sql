-- understat.db -- eigene, selbst-tragende Datei für ALLE understat-Daten:
-- sowohl die granularen Spiel-/Schuss-Rohdaten aus understat/json/ (von
-- understat_ingest.py befüllt) als auch die Saison-Aggregate + die
-- kicker-Verknüpfung, die ursprünglich in kicker.db lagen (von
-- understat_mirror.py gespiegelt, siehe unten). Bewusst NICHT in kicker.db
-- (read-only für dieses Webtool, siehe db.py) und NICHT in planner.db (das
-- ist für Handeingaben dieses Webtools reserviert, siehe schema_planner.sql)
-- -- eine dritte, eigenständige Datei, in der die Views (views.sql) die
-- komplette understat-Verknüpfung finden, ohne kicker.db dafür anfassen zu
-- müssen.
--
-- understat_match_id verknüpft understat_player_match/understat_shot
-- (unten) mit understat_match (dieselbe Datei jetzt), understat_player_id
-- mit xref_player.understat_player_id -- die eigentliche Verknüpfung zu
-- kicker-IDs passiert weiterhin erst zur Lesezeit über TEMP VIEWs
-- (views.sql), nicht hier.

CREATE TABLE IF NOT EXISTS understat_player_match (
  roster_id            TEXT PRIMARY KEY, -- understat-Roster-Zeilen-ID, z.B. "416830"
  understat_match_id   TEXT NOT NULL,
  understat_player_id  TEXT NOT NULL,
  understat_team_id    TEXT NOT NULL,
  h_a                  TEXT NOT NULL,     -- 'h' | 'a'
  position             TEXT,              -- z.B. 'DMC', 'Sub'
  position_order       INTEGER,
  minutes              INTEGER,
  goals                INTEGER,
  own_goals            INTEGER,
  shots                INTEGER,
  xg                   REAL,
  key_passes           INTEGER,
  assists              INTEGER,
  xa                   REAL,
  xgchain              REAL,
  xgbuildup            REAL,
  yellow_card          INTEGER,
  red_card             INTEGER,
  roster_in            TEXT,              -- roster_id des eingewechselten Spielers, '0' = keiner
  roster_out           TEXT               -- roster_id des ausgewechselten Spielers, '0' = keiner
);

CREATE INDEX IF NOT EXISTS idx_upm_match ON understat_player_match (understat_match_id);
CREATE INDEX IF NOT EXISTS idx_upm_player ON understat_player_match (understat_player_id);

CREATE TABLE IF NOT EXISTS understat_shot (
  shot_id               TEXT PRIMARY KEY, -- understat-Schuss-ID, z.B. "378393"
  understat_match_id    TEXT NOT NULL,
  minute                INTEGER,
  result                TEXT,             -- 'Goal' | 'SavedShot' | 'BlockedShot' | 'MissedShots' | 'ShotOnPost' | ...
  x                     REAL,             -- 0..1, Spielfeldkoordinate
  y                     REAL,
  xg                    REAL,
  understat_player_id   TEXT,
  h_a                   TEXT,             -- 'h' | 'a'
  situation             TEXT,             -- 'OpenPlay' | 'SetPiece' | 'FromCorner' | 'Penalty' | 'DirectFreekick'
  season                INTEGER,
  shot_type             TEXT,             -- 'RightFoot' | 'LeftFoot' | 'Head' | ...
  player_assisted_name  TEXT,             -- Rohname aus der Quelle, keine understat-ID verfügbar
  last_action           TEXT
);

CREATE INDEX IF NOT EXISTS idx_shot_match ON understat_shot (understat_match_id);
CREATE INDEX IF NOT EXISTS idx_shot_player ON understat_shot (understat_player_id);

-- ----------------------------------------------------------------------
-- Gespiegelte Tabellen (understat_mirror.py) -- Ursprung bleibt kicker.db,
-- hier nur Lesequelle. Spaltenlisten 1:1 aus kicker.db übernommen. Drei
-- Felder sind aus understat/json/ nicht rekonstruierbar (stehen nur in der
-- Saison-"teams"-Payload der externen Pipeline, die hier nicht vorliegt):
-- understat_team_match.ppda_*/deep*/xpts, understat_player_season.position/
-- team_title, understat_match.forecast_w/d/l -- deshalb Spiegeln, kein
-- einmaliges Verschieben mit Löschen in kicker.db.
-- ----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS understat_team (
  understat_team_id TEXT PRIMARY KEY,    -- '117' (numerische understat-ID als Text)
  title              TEXT NOT NULL       -- 'Bayern Munich'
);

CREATE TABLE IF NOT EXISTS understat_player (
  understat_player_id TEXT PRIMARY KEY,  -- '223'
  player_name          TEXT NOT NULL     -- 'Joshua Kimmich'
);

CREATE TABLE IF NOT EXISTS understat_match (
  understat_match_id TEXT PRIMARY KEY,   -- '14173'
  season              INTEGER NOT NULL,  -- 2020 = Saison 2020/21
  home_team_id        TEXT REFERENCES understat_team(understat_team_id),
  away_team_id        TEXT REFERENCES understat_team(understat_team_id),
  home_goals           INTEGER,
  away_goals            INTEGER,
  home_xg               REAL,
  away_xg                REAL,
  kickoff_utc           TEXT,             -- ISO 8601 UTC
  forecast_w            REAL,
  forecast_d            REAL,
  forecast_l            REAL
);

CREATE TABLE IF NOT EXISTS understat_player_season (
  understat_player_id TEXT NOT NULL REFERENCES understat_player(understat_player_id),
  season                INTEGER NOT NULL,
  team_title             TEXT,            -- Roh-Feld, bei Saisonwechsel-Transfer komma-separiert
  games                  INTEGER,
  time                   INTEGER,          -- Minuten
  goals                  INTEGER,
  xg                      REAL,
  assists                 INTEGER,
  xa                       REAL,
  shots                    INTEGER,
  key_passes               INTEGER,
  yellow_cards              INTEGER,
  red_cards                 INTEGER,
  position                  TEXT,          -- z. B. 'F M S', roh -- nicht mit kicker-Position mischen
  npg                        INTEGER,
  npxg                        REAL,
  xgchain                      REAL,
  xgbuildup                     REAL,
  PRIMARY KEY (understat_player_id, season)
);

CREATE TABLE IF NOT EXISTS understat_team_match (
  understat_match_id TEXT NOT NULL REFERENCES understat_match(understat_match_id),
  understat_team_id  TEXT NOT NULL REFERENCES understat_team(understat_team_id),
  h_a                 TEXT,               -- 'h' | 'a'
  xg                   REAL,
  xga                   REAL,
  npxg                  REAL,
  npxga                 REAL,
  npxgd                 REAL,
  ppda_att              INTEGER,
  ppda_def              INTEGER,
  ppda_allowed_att      INTEGER,
  ppda_allowed_def      INTEGER,
  deep                  INTEGER,
  deep_allowed          INTEGER,
  scored                INTEGER,
  missed                INTEGER,
  xpts                  REAL,
  pts                   INTEGER,
  result                TEXT,             -- 'w' | 'd' | 'l'
  PRIMARY KEY (understat_match_id, understat_team_id)
);

-- Verknüpfung zu kicker-IDs -- gespiegelt aus kicker.xref_player/xref_team
-- (dort von der externen Ingest-Pipeline berechnet, siehe PROJECT_CONTEXT.md
-- Abschnitt 7). player_id/team_id sind kicker-IDs (pl-k.../tm-k...), aber
-- ohne erzwungene Cross-DB-FK, weil kicker.db eine andere Datei ist.
CREATE TABLE IF NOT EXISTS xref_player (
  kicker_player_id     TEXT PRIMARY KEY,
  understat_player_id  TEXT REFERENCES understat_player(understat_player_id),
  method                 TEXT NOT NULL,   -- 'club+surname' | 'club+surname+ambiguous' | ...
  confidence             REAL NOT NULL,   -- 0..1
  note                    TEXT            -- z. B. Hinweis auf Namensduplikat im Verein
);

CREATE TABLE IF NOT EXISTS xref_team (
  kicker_team_id     TEXT PRIMARY KEY,
  understat_team_id  TEXT NOT NULL UNIQUE REFERENCES understat_team(understat_team_id),
  method              TEXT NOT NULL,      -- z. B. 'schedule_fingerprint'
  confidence          REAL NOT NULL,      -- 0..1
  derived_from_season INTEGER             -- welche Saison zur Ableitung diente
);
