-- Ingest-Schema für kicker-Managerspiel-Daten.
-- Nur Ingest: keine Views, keine abgeleiteten Kennzahlen.

CREATE TABLE IF NOT EXISTS raw_payload (
    id            INTEGER PRIMARY KEY,
    url           TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- 'season' | 'round' | 'understat' | 'ligainsider'
    fetched_at    TEXT NOT NULL,          -- ISO 8601 UTC
    content_hash  TEXT NOT NULL,          -- sha256 des Payloads
    payload       TEXT NOT NULL,
    UNIQUE (url, content_hash)            -- Neuabruf legt nur bei Änderung eine neue Zeile an
);

CREATE TABLE IF NOT EXISTS season (
    season_id     TEXT PRIMARY KEY,       -- 'se-k00012025'
    liga          INTEGER NOT NULL,       -- 1 | 2 | 3
    jahr          INTEGER NOT NULL,       -- 2025 = Saison 2025/26
    matchdays     INTEGER
);

CREATE TABLE IF NOT EXISTS team (
    team_id       TEXT PRIMARY KEY,       -- 'tm-k00000014'
    name          TEXT                    -- NULL, wenn nicht in den Daten enthalten
);

CREATE TABLE IF NOT EXISTS player (
    player_id     TEXT PRIMARY KEY,       -- 'pl-k00070605'
    first_name    TEXT,
    last_name     TEXT,
    display_name  TEXT,
    display_long_name TEXT,
    birthday      TEXT,
    country_code  TEXT
);

CREATE TABLE IF NOT EXISTS player_season (
    player_id     TEXT NOT NULL REFERENCES player(player_id),
    season_id     TEXT NOT NULL REFERENCES season(season_id),
    team_id       TEXT REFERENCES team(team_id),
    position      TEXT,
    market_value  INTEGER,
    shirt_number  TEXT,
    height        INTEGER,
    weight        INTEGER,
    active        INTEGER,
    -- Spiegel des ratingBreakDown, inkl. Herkunftszeitstempel wegen Falle 1
    rating_sum    INTEGER,
    rating_grade  INTEGER,
    rating_goals  INTEGER,
    rating_cards  INTEGER,
    rating_assists INTEGER,
    rating_starter INTEGER,
    rating_mvp    INTEGER,
    rating_clean_sheet INTEGER,
    rating_joker  INTEGER,
    average_grade INTEGER,
    goals         INTEGER,
    assists       INTEGER,
    cards_yellow_red INTEGER,
    cards_red     INTEGER,
    starter       INTEGER,
    mvp           INTEGER,
    clean_sheet   INTEGER,
    joker         INTEGER,
    rating_was_imported INTEGER,
    source_fetched_at TEXT NOT NULL,
    -- 'payload' = aus der kicker-Saisondatei, 'abgeleitet' = aus player_match
    -- rekonstruiert (kmgr.ingest.derive_player_season), weil die Saisondatei
    -- nur den aktuellen Verein listet und Ligawechsler dort fehlen, siehe
    -- PROJECT_CONTEXT.md Abschnitt 2.
    herkunft      TEXT NOT NULL DEFAULT 'payload',
    PRIMARY KEY (player_id, season_id)
);

CREATE TABLE IF NOT EXISTS match (
    match_id      TEXT PRIMARY KEY,       -- 'mt-k05051048'
    season_id     TEXT NOT NULL REFERENCES season(season_id),
    matchday      INTEGER NOT NULL,
    home_team_id  TEXT REFERENCES team(team_id),
    guest_team_id TEXT REFERENCES team(team_id),
    kickoff_utc   TEXT,                   -- ISO 8601 UTC, aus date (ms) konvertiert
    kickoff_ms    INTEGER,                -- Originalwert unverändert
    home_score    INTEGER,                -- NULL bis Spieltagsdatei geladen (bzw. Spiel nicht FINISHED)
    guest_score   INTEGER,
    state         TEXT
);

CREATE TABLE IF NOT EXISTS player_match (
    player_id     TEXT NOT NULL REFERENCES player(player_id),
    match_id      TEXT NOT NULL REFERENCES match(match_id),
    status        TEXT,                   -- STARTER | BENCH | INACTIVE
    points        INTEGER,
    grade         INTEGER,                -- Note × 100, NULL wenn keine Note
    goals         INTEGER,
    assists       INTEGER,
    pts_grade     INTEGER,
    pts_goals     INTEGER,
    pts_cards     INTEGER,
    pts_assists   INTEGER,
    pts_starter   INTEGER,
    pts_mvp       INTEGER,
    pts_joker     INTEGER,
    pts_clean_sheet INTEGER,
    missed_info   TEXT,
    PRIMARY KEY (player_id, match_id)
);

CREATE INDEX IF NOT EXISTS idx_match_season_matchday ON match (season_id, matchday);
CREATE INDEX IF NOT EXISTS idx_player_match_match ON player_match (match_id);
CREATE INDEX IF NOT EXISTS idx_player_season_season_team ON player_season (season_id, team_id);
-- idx_player_season_herkunft wird nicht hier, sondern in der Migration
-- angelegt (kmgr.db.connect._migrate_kicker_db) -- CREATE INDEX auf eine
-- Spalte, die eine bestehende Tabelle noch nicht hat, schlägt fehl, bevor
-- die Migration sie per ALTER TABLE ergänzt hat.

-- understat-Daten: eigener Namensraum, global (season-unabhängige IDs, wie bei
-- kicker team/player -- understat-Team- und Spieler-IDs sind über alle
-- Saisons stabil, geprüft). Deckt nur die 1. Bundesliga ab.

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
    kickoff_utc           TEXT,             -- ISO 8601 UTC (Quelle liefert bereits UTC, siehe Falle unten)
    forecast_w            REAL,
    forecast_d            REAL,
    forecast_l            REAL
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

CREATE INDEX IF NOT EXISTS idx_understat_match_season ON understat_match (season);
CREATE INDEX IF NOT EXISTS idx_understat_team_match_team ON understat_team_match (understat_team_id);

-- Verknüpfung kicker <-> understat. Wird zur Abfragezeit gejoint, nie werden
-- understat-Werte in kicker-Felder (oder umgekehrt) geschrieben.

CREATE TABLE IF NOT EXISTS xref_team (
    kicker_team_id     TEXT PRIMARY KEY REFERENCES team(team_id),
    understat_team_id  TEXT NOT NULL UNIQUE REFERENCES understat_team(understat_team_id),
    method              TEXT NOT NULL,      -- z. B. 'schedule_fingerprint'
    confidence          REAL NOT NULL,      -- 0..1
    derived_from_season INTEGER             -- welche Saison zur Ableitung diente
);

CREATE TABLE IF NOT EXISTS xref_player (
    kicker_player_id     TEXT PRIMARY KEY REFERENCES player(player_id),
    understat_player_id  TEXT REFERENCES understat_player(understat_player_id),
    method                 TEXT NOT NULL,   -- 'club+surname' | 'club+surname+ambiguous' | ...
    confidence             REAL NOT NULL,   -- 0..1
    note                    TEXT            -- z. B. Hinweis auf Namensduplikat im Verein
);

CREATE INDEX IF NOT EXISTS idx_xref_player_understat ON xref_player (understat_player_id);
