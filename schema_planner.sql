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
  ('ligainsider_status', 'player', 'skala', 1, 'Zuletzt bestätigter LigaInsider-Status, Wert = "status_code|grund"'),
  ('einsatzverein',      'player', 'text',  1, 'Verein, für den der Spieler TATSÄCHLICH aufläuft, wenn er von der kicker-Registrierung abweicht: tm-k... bei Leihe innerhalb der Liga, "KEINER" bei Ligaabgang. Die kicker-Saisondatei ist eine Registrierungs-Momentaufnahme (PROJECT_CONTEXT.md Abschnitt 2) und bildet späte Leihen/Abgänge nicht ab -- real aufgefallen: Zetterer stand mit 1,5 Mio. und 108 Prognosepunkten bei Frankfurt, wechselte aber nach Leeds (Ligaabgang, Regel 3.6: bleibt im Kader, kann nicht mehr punkten), und Atubolu ist bei Freiburg registriert, spielt aber auf Leihbasis für Frankfurt -- was ein Torwart-Trio aus Freiburger Ersatzkeepern wertlos macht.');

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

-- ==========================================================================
-- Vorberechnete Kaderbau-Grundlage (optimizer_kaderbasis.py)
--
-- Warum als Tabellen und nicht bei jedem Lauf frisch per SQL: der
-- Kandidaten-Pool zieht 24 Merkmale aus vier angehaengten Datenbanken
-- (kicker, understat, ligainsider, planner-Modelle) zusammen. Wird das je
-- Optimierungslauf ad hoc neu gebaut, ist jede Runde eine neue Gelegenheit,
-- es anders oder unvollstaendig zu machen -- real passiert: ein Trio-Sweep
-- prueft nur 5 von 18 moeglichen Torwart-Trios, weil die Kandidatenliste
-- von Hand getippt statt aus den Daten erzeugt wurde. Materialisiert ist
-- die Grundlage einmal sauber gerechnet, danach billig und bei jedem Lauf
-- identisch abfragbar.
-- ==========================================================================

CREATE TABLE IF NOT EXISTS kader_kandidat (
  player_id              TEXT NOT NULL,
  season_id              TEXT NOT NULL,
  name                   TEXT,
  position               TEXT,            -- kicker-Position (GOALKEEPER/...)
  team_id                TEXT,
  team_name              TEXT,
  market_value           INTEGER,
  -- Modellwerte (model_gesamteinschaetzung / model_einsatzzeit_prediction)
  punkteausbeute         REAL,
  einsatzsicherheit      REAL,
  -- Regel-Merkmale aus kaderregel (LigaInsider/understat)
  li_position            TEXT,            -- 'Innenverteidiger'/'Linksverteidiger'/... (Regel 2)
  standard_schuetze      INTEGER,         -- Elfmeter-/Freistosstore > 0 (Regel 7)
  weisse_westen_quote    REAL,            -- des Vereins, Vorsaison (Regel 12)
  xg_pro_90              REAL,
  xa_pro_90              REAL,
  -- Bootstrap-Kennzahlen aus der ZIELLIGA (optimizer_simulator.load_bootstrap_pools):
  -- macht sichtbar, wessen Werte gemessen und wessen geschaetzt sind. Der
  -- fehlende Liga-Filter war ein realer Bug (Liga-2/3-Punkte zaehlten wie
  -- Bundesligapunkte) -- deshalb hier ausdruecklich liga-bezogen.
  n_spiele_liga          INTEGER,
  mittel_punkte          REAL,
  streuung_punkte        REAL,
  p_startelf             REAL,
  hat_echte_historie     INTEGER,         -- 0 = Fallback-Pool statt eigener Historie
  computed_at            TEXT NOT NULL,
  PRIMARY KEY (player_id, season_id)
);

-- Alle Vereine mit mindestens drei Torhuetern -- per Query erzeugt, nie von
-- Hand. Damit ist die Vollstaendigkeit des Trio-Sweeps (Regel 1)
-- strukturell garantiert statt von der Sorgfalt beim Tippen abhaengig.
-- `punkte_je_trio_mio` bewertet bewusst nur die Punkte des STAMMKEEPERS je
-- Trio-Gesamtkosten: GK2/GK3 kommen praktisch nie zum Einsatz, ihre Punkte
-- materialisieren sich nicht (ein Trio nach Gesamtpunkten je Mio. zu
-- bewerten war ein Fehler im ersten Anlauf).
CREATE TABLE IF NOT EXISTS torwart_trio (
  team_id             TEXT NOT NULL,
  season_id           TEXT NOT NULL,
  team_name           TEXT,
  n_torhueter         INTEGER,
  stamm_player_id     TEXT,
  stamm_name          TEXT,
  stamm_market_value  INTEGER,
  stamm_punkte        REAL,
  trio_player_ids     TEXT,               -- kommagetrennt, guenstigstes zulaessiges Trio
  trio_kosten         INTEGER,
  trio_punkte         REAL,               -- Summe der drei; sie schliessen einander aus,
                                          -- ihre Saisonerwartungen sind also additiv
  punkte_je_trio_mio  REAL,
  weisse_westen_quote REAL,
  computed_at         TEXT NOT NULL,
  PRIMARY KEY (team_id, season_id)
);

-- Ein Optimierungslauf mit seinen Nebenbedingungen und seinem Ergebnis.
-- `n_kandidaten_geprueft` haelt fest, ueber wie viele Kandidaten tatsaechlich
-- optimiert wurde -- macht eine unvollstaendige Aufzaehlung nachtraeglich
-- sichtbar, statt sie im Wegwerf-Skript verschwinden zu lassen.
CREATE TABLE IF NOT EXISTS kader_lauf (
  id                    INTEGER PRIMARY KEY,
  season_id             TEXT NOT NULL,
  beschreibung          TEXT,
  budget                REAL,
  nebenbedingungen      TEXT,             -- JSON/Freitext: club_limit, Trio-Zwang, ...
  lineup_modus          TEXT,             -- 'informiert' | 'ex_ante' | 'perfekte_vorsicht'
  n_kandidaten_geprueft INTEGER,
  median                REAL,
  q10                   REAL,
  q75                   REAL,
  kosten                REAL,
  erstellt_am           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kader_lauf_spieler (
  kader_lauf_id INTEGER NOT NULL REFERENCES kader_lauf(id),
  player_id     TEXT NOT NULL,
  position      TEXT,
  PRIMARY KEY (kader_lauf_id, player_id)
);

-- Grenznutzen je Position: wie viele Punkte bringt eine zusaetzliche
-- Million am Rand? Im Optimum muessen diese Wechselkurse ueber alle
-- Positionen nah beieinander liegen (Aequimarginalprinzip) -- das ist der
-- ueberpruefbare Beleg, dass Punkte-pro-Million ueber ALLE Positionen
-- angewandt wurde und nicht nur beim Torwart.
CREATE TABLE IF NOT EXISTS grenznutzen (
  kader_lauf_id   INTEGER NOT NULL REFERENCES kader_lauf(id),
  position        TEXT NOT NULL,
  delta_mio       REAL NOT NULL,          -- Budgetaenderung der Position
  delta_median    REAL,                   -- resultierende Median-Aenderung
  punkte_je_mio   REAL,
  PRIMARY KEY (kader_lauf_id, position, delta_mio)
);

-- Kaderaufbau-Faustregeln aus der Community (erfahrene Spieler, Foren,
-- Guides) -- bewusst getrennt von `annotation` (die ist spieler-/
-- teambezogen, hier geht es um allgemeine Strategie ohne festen Bezug zu
-- einer entity_id). Jede Regel ist eine zu prüfende Hypothese, keine
-- übernommene Wahrheit (Projektphilosophie, siehe PROJECT_CONTEXT.md 4.1
-- "Residuen sind Kandidaten, keine Kaufsignale") -- `eigene_pruefung` hält
-- fest, ob und wie wir sie mit eigenen Daten/dem Simulator abgeglichen
-- haben, bleibt NULL solange offen.
CREATE TABLE IF NOT EXISTS kaderregel (
  id              INTEGER PRIMARY KEY,
  thema           TEXT NOT NULL,   -- z.B. 'torwart_trio', 'budget_abwehr_sturm'
  regel           TEXT NOT NULL,   -- die Faustregel, kurz und konkret
  begruendung     TEXT,            -- warum, laut Quelle
  quelle          TEXT,
  konfidenz       INTEGER,         -- 0-100, wie verbreitet/einhellig in den Quellen
  eigene_pruefung TEXT,            -- Abgleich mit eigenen Daten/Simulator, NULL = offen
  erfasst_am      TEXT NOT NULL
);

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

-- Einsatzzeit-Prognose (analysis_einsatzzeit.py): erwartete Startelf-/
-- Einsatzquote der Zielsaison aus Vorsaison-Kennzahlen (kicker) + Prozess-
-- Signalen (understat Minutenanteil/Positionsstreuung, LigaInsider-Einsätze).
-- Analog zu model_points_prediction/model_price_prediction, eigene Tabelle
-- statt Wiederverwendung, weil die Zielgröße eine Quote in [0,1] ist, keine
-- absolute Punktzahl -- eigenes Logit-Modell (analysis_einsatzzeit.py),
-- eigenes R^2, eigene Spaltenlogik.
CREATE TABLE IF NOT EXISTS model_einsatzzeit_prediction (
  player_id                TEXT NOT NULL,
  season_id                TEXT NOT NULL,
  erwartete_startelf_quote REAL,    -- 0..1, Anteil Spieltage als Startelf
  erwartete_einsatzquote   REAL,    -- 0..1, Startelf+Joker zusammen
  einsatzsicherheit_score  REAL,    -- 0..100, kombinierter Konfidenz-Score
  basis                    TEXT,    -- welche Quellen eingeflossen sind, z.B. 'kicker+understat+ligainsider'
  model_r2                 REAL,
  computed_at               TEXT NOT NULL,
  PRIMARY KEY (player_id, season_id)
);

-- Gesamteinschätzung (analysis_gesamteinschaetzung.py): führt
-- model_points_prediction, model_note_bias (Prozess-vs-Note-Residuum, in
-- Punkte umgerechnet) und model_einsatzzeit_prediction zu EINER
-- Punkteausbeute-Schätzung zusammen und faltet die qualitative
-- Einschätzung aus annotation (schluessel='talent', websuche-gestützt) als
-- Korrekturfaktor ein. Bewusst eine eigene, materialisierte Tabelle statt
-- einer reinen View -- die qualitative Korrektur ist nicht rein
-- SQL-ableitbar (Freitext-Bewertung aus der Websuche), deshalb Batch-Job
-- mit Snapshot-Zeitstempel wie die anderen model_*-Tabellen.
CREATE TABLE IF NOT EXISTS model_gesamteinschaetzung (
  player_id                TEXT NOT NULL,
  season_id                TEXT NOT NULL,
  punkte_basis              REAL,   -- model_points_prediction.predicted_points
  punkte_notekorrektur      REAL,   -- aus model_note_bias-Residuum abgeleiteter Punkte-Zuschlag/-abschlag
  punkte_qualitativ_delta   REAL,   -- Zu-/Abschlag aus annotation (websuche), kann 0 sein
  punkteausbeute_final      REAL,   -- Summe der drei obigen
  einsatzsicherheit_score   REAL,   -- aus model_einsatzzeit_prediction
  qualitativ_begruendung    TEXT,   -- Kurzfassung der websuche-Erkenntnis, falls vorhanden
  computed_at                TEXT NOT NULL,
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
