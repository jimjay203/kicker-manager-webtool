-- planner.db -- ausschließlich Handeingaben dieses Webtools (annotation,
-- szenario) plus gecachte Modell-/Simulationsläufe. Getrennt von der extern
-- erzeugten kicker.db (siehe db.py), damit die Ingest-Datenbank jederzeit
-- weggeworfen und neu aufgebaut werden kann, ohne Handarbeit zu verlieren.
-- Zwei unverhandelbare Regeln (PROJECT_CONTEXT.md Abschnitt 6):
-- Handeingaben landen nie in den Ingest-Tabellen, und der Ingest
-- überschreibt sie nie.
--
-- raw_payload/meldung/xref_player/xref_team (LigaInsider-Sammeln/-Zuordnung)
-- sind nach schema_ligainsider.sql umgezogen -- eigene, schreibbar
-- angehängte Datei (db.py), damit planner.db wirklich nur noch Handeingaben
-- + Modell-Cache enthält. Die understat-Verknüpfung liegt seit
-- understat_mirror.py ebenfalls in einer eigenen Datei,
-- understat.xref_player/understat.xref_team (schema_understat.sql).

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

-- Note-Bias (analysis_note_bias.py, PROJECT_CONTEXT.md 9.5): wie stark die
-- kicker-Note eines Spielers von dem abweicht, was seine Prozessdaten
-- (understat xG/xA fuer Angriff/Mittelfeld, LigaInsider-Rankings fuer
-- Abwehr/Torwart) vorhersagen wuerden. Drei Domains, weil die verfuegbaren
-- Prozessmerkmale sich grundlegend unterscheiden. Ein Abwehrspieler bekommt
-- bewusst ZWEI Zeilen (Angriffsbeteiligung ueber understat UND Defensivarbeit
-- ueber LigaInsider, keine Prioritaet zwischen beiden) -- deshalb domain Teil
-- der PK, nicht player_id/season_id allein.

CREATE TABLE IF NOT EXISTS model_note_bias (
  player_id      TEXT NOT NULL,
  season_id      TEXT NOT NULL,
  domain         TEXT NOT NULL,   -- 'angriff_mittelfeld' | 'abwehr' | 'torwart'
  predicted_note REAL,            -- aus Prozessdaten vorhergesagt (hoeher = besser)
  actual_note    REAL,            -- tatsaechlicher Saison-Notendurchschnitt
  residual       REAL,            -- predicted - actual; positiv = von kicker unterbewertet
  model_r2       REAL,
  computed_at    TEXT NOT NULL,
  PRIMARY KEY (player_id, season_id, domain)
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
