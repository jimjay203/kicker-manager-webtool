-- planner.db -- Handeingaben und abgeleitete Zusatzinformation dieses
-- Webtools. Getrennt von der extern erzeugten kicker.db (siehe db.py),
-- damit die Ingest-Datenbank jederzeit weggeworfen und neu aufgebaut werden
-- kann, ohne Handarbeit zu verlieren. Zwei unverhandelbare Regeln
-- (PROJECT_CONTEXT.md Abschnitt 6): Handeingaben landen nie in den
-- Ingest-Tabellen, und der Ingest überschreibt sie nie.
--
-- xref_player/xref_team hier sind nur für neue, von diesem Webtool selbst
-- angebundene Quellen (aktuell LigaInsider) reserviert -- die
-- understat-Verknüpfung ist bereits Teil der Ingest-Pipeline und liegt
-- schreibgeschützt in kicker.xref_player/kicker.xref_team.

-- Rohpayloads, die dieses Webtool SELBST abruft (aktuell nur LigaInsider --
-- kicker/understat bleiben Sache der externen Ingest-Pipeline und deren
-- eigener raw_payload-Tabelle in kicker.db). Eigene Tabelle statt Zugriff auf
-- kicker.raw_payload, weil kicker.db read-only angehängt ist (siehe db.py).
CREATE TABLE IF NOT EXISTS raw_payload (
  id           INTEGER PRIMARY KEY,
  url          TEXT NOT NULL,
  kind         TEXT NOT NULL,        -- 'ligainsider'
  fetched_at   TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  payload      TEXT NOT NULL,
  UNIQUE (url, content_hash)
);

CREATE TABLE IF NOT EXISTS annotation (
  id          INTEGER PRIMARY KEY,
  entity_typ  TEXT NOT NULL,      -- 'player' | 'team'
  entity_id   TEXT NOT NULL,      -- pl-k... / tm-k...
  schluessel  TEXT NOT NULL,      -- siehe annotation_typ
  wert        TEXT,
  konfidenz   INTEGER,            -- 0-100, NULL bei Fakten
  gueltig_ab  TEXT NOT NULL,
  gueltig_bis TEXT,               -- NULL = aktuell
  quelle      TEXT,
  notiz       TEXT,
  erfasst_am  TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS annotation_aktuell
  ON annotation (entity_typ, entity_id, schluessel)
  WHERE gueltig_bis IS NULL;

CREATE INDEX IF NOT EXISTS idx_annotation_entity ON annotation (entity_typ, entity_id);

-- Erlaubte Schlüssel und Wertebereiche, damit nicht 'kapitaen', 'Kapitän'
-- und 'captain' nebeneinander entstehen. Wird zur Laufzeit gegen die
-- Annotations-Eingabe geprüft (routers/annotations.py), nicht als Python-
-- Konstante dupliziert.
CREATE TABLE IF NOT EXISTS annotation_typ (
  schluessel   TEXT PRIMARY KEY,
  entity_typ   TEXT NOT NULL,
  wertebereich TEXT,              -- 'bool' | 'rang' | 'datum' | 'skala'
  ist_fakt     INTEGER NOT NULL,  -- 1 = überprüfbar, 0 = Einschätzung
  beschreibung TEXT
);

INSERT OR IGNORE INTO annotation_typ (schluessel, entity_typ, wertebereich, ist_fakt, beschreibung) VALUES
  ('kapitaen',           'player', 'bool',  1, 'Mannschaftskapitän'),
  ('vize_kapitaen',      'player', 'bool',  1, 'Stellvertretender Kapitän -- Rotationsindikator'),
  ('elfmeter',           'player', 'rang',  0, 'Elfmeterschütze, Rang 1 = erste Wahl'),
  ('freistoss',          'player', 'rang',  0, 'Freistoßschütze, Rang 1 = erste Wahl'),
  ('talent',             'player', 'skala', 0, 'Einsatzchance/Startelfpotenzial, datierte Prognose'),
  ('europapokal',        'team',   'bool',  1, 'Nimmt an CL/EL/Conference League teil'),
  ('vertrag_bis',        'player', 'datum', 1, 'Vertragsende'),
  ('ligainsider_status', 'player', 'skala', 1, 'Zuletzt bestätigter LigaInsider-Status, Wert = "status_code|grund"');

-- Zuordnung zu externen Quellen jenseits der bereits fertigen
-- understat-Verknüpfung (die liegt in kicker.xref_player/kicker.xref_team).
CREATE TABLE IF NOT EXISTS xref_player (
  player_id   TEXT NOT NULL,
  quelle      TEXT NOT NULL,      -- 'ligainsider'
  externe_id  TEXT NOT NULL,
  methode     TEXT,               -- 'id' | 'name+verein' | 'manuell'
  konfidenz   INTEGER,
  PRIMARY KEY (player_id, quelle)
);

CREATE TABLE IF NOT EXISTS xref_team (
  team_id     TEXT NOT NULL,
  season_id   TEXT NOT NULL,
  quelle      TEXT NOT NULL,
  externe_id  TEXT NOT NULL,
  PRIMARY KEY (team_id, season_id, quelle)
);

-- Meldungen als Ereignisse, nie überschreiben (PROJECT_CONTEXT.md 5.1).
-- Der Scraper, der diese Tabelle befüllt, ist nicht Teil dieses Auftrags
-- (siehe README.md "Nicht gebaut") -- Tabelle und Bestätigungs-Endpoint
-- stehen bereit, bleiben aber bis dahin leer.
CREATE TABLE IF NOT EXISTS meldung (
  id              INTEGER PRIMARY KEY,
  quelle          TEXT NOT NULL,
  externe_id      TEXT,
  veroeffentlicht TEXT,            -- Zeitstempel der Quelle (geschätzt, siehe 5.1)
  abgerufen_am    TEXT NOT NULL,
  player_extern   TEXT,
  spieler_name    TEXT,            -- Anzeigename der Quelle, für den Zuordnungsvorschlag
  team_extern     TEXT,
  status_code     TEXT,            -- aus dem Icon-Dateinamen
  grund           TEXT,
  rohtext         TEXT,
  verarbeitet     INTEGER NOT NULL DEFAULT 0,
  annotation_id   INTEGER          -- gesetzt nach Bestätigung
);

CREATE INDEX IF NOT EXISTS idx_meldung_verarbeitet ON meldung (verarbeitet);
CREATE INDEX IF NOT EXISTS idx_meldung_player ON meldung (player_extern);

-- Termine außerhalb der Liga (Pokal, Europapokal).
CREATE TABLE IF NOT EXISTS termin (
  id         INTEGER PRIMARY KEY,
  team_id    TEXT,               -- NULL = betrifft alle Teilnehmer
  wettbewerb TEXT NOT NULL,
  runde      TEXT,
  datum_von  TEXT NOT NULL,
  datum_bis  TEXT,
  quelle     TEXT
);

-- Benannte Kaderentwürfe (Kader-Editor, routers/squad.py).
CREATE TABLE IF NOT EXISTS szenario (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  season_id   TEXT NOT NULL,
  notiz       TEXT,
  erstellt_am TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS szenario_spieler (
  szenario_id INTEGER NOT NULL REFERENCES szenario(id),
  player_id   TEXT NOT NULL,
  PRIMARY KEY (szenario_id, player_id)
);

-- Ergebnisse der Analyse-Batchläufe (analysis_price_residuals.py,
-- analysis_points_forecast.py) -- Regressionen, kein reines SQL-Aggregat,
-- deshalb als Python-Job vorberechnet und hier gecacht, statt bei jeder
-- Anfrage neu gefittet zu werden.
CREATE TABLE IF NOT EXISTS model_price_prediction (
  player_id      TEXT NOT NULL,
  season_id      TEXT NOT NULL,
  predicted_price REAL,
  residual_pct   REAL,
  model_r2       REAL,
  computed_at    TEXT NOT NULL,
  PRIMARY KEY (player_id, season_id)
);

CREATE TABLE IF NOT EXISTS model_points_prediction (
  player_id        TEXT NOT NULL,
  season_id        TEXT NOT NULL,
  predicted_points REAL,
  hat_vorsaison    INTEGER,
  model_r2         REAL,
  computed_at      TEXT NOT NULL,
  PRIMARY KEY (player_id, season_id)
);

-- Simulationsergebnisse (Bootstrap-Simulator, optimizer_simulator.py) --
-- Hintergrundjob, Ergebnis gecacht statt im Request neu berechnet.
CREATE TABLE IF NOT EXISTS simulation_lauf (
  id           INTEGER PRIMARY KEY,
  szenario_id  INTEGER REFERENCES szenario(id),
  status       TEXT NOT NULL DEFAULT 'pending',  -- 'pending' | 'running' | 'done' | 'error'
  n_seasons    INTEGER NOT NULL,
  gestartet_am TEXT NOT NULL,
  beendet_am   TEXT,
  fehler       TEXT
);

CREATE TABLE IF NOT EXISTS simulation_ergebnis (
  simulation_lauf_id INTEGER NOT NULL REFERENCES simulation_lauf(id),
  season_index       INTEGER NOT NULL,
  gesamtpunkte       REAL NOT NULL,
  PRIMARY KEY (simulation_lauf_id, season_index)
);
