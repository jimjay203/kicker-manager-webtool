-- ligainsider.db -- eigene Datei für alles, was dieses Webtool von
-- LigaInsider selbst abruft: die bereits laufende Verletzten-/Gesperrten-
-- Pipeline (Sammeln/Extrahieren/Vorschlagen/Bestätigen, PROJECT_CONTEXT.md
-- 5.1, hierher umgezogen aus schema_planner.sql -- Spaltenlisten
-- unverändert) sowie die neuen Ranking-Tabellen
-- (ligainsider_ranking_scraper.py/_ingest.py, PROJECT_CONTEXT.md 5.1
-- Ergänzung). Getrennt von planner.db, damit planner.db ausschließlich
-- echte Handeingaben (annotation, szenario) plus gecachte Modell-/
-- Simulationsläufe enthält -- getrennt von kicker.db/understat.db, weil
-- diese Datei (anders als jene) vom Webprozess selbst beschrieben wird
-- (news_queue.py-Router schreibt zur Laufzeit über ligainsider_confirm.py),
-- also schreibbar angehängt (siehe db.py), nicht read-only.
--
-- xref_player/xref_team hier sind bewusst nur für LigaInsider reserviert --
-- die understat-Verknüpfung ist strukturell anders (ID-basiert, nicht
-- Namens-/Vereinsabgleich) und liegt in understat.xref_player/xref_team
-- (schema_understat.sql).

-- Rohpayloads, die dieses Webtool selbst abruft -- Verletzten-/Gesperrten-
-- Seite (kind='ligainsider') und Ranking-Seiten (kind='ligainsider_ranking').
-- Eigene Tabelle statt Zugriff auf kicker.raw_payload, weil kicker.db
-- read-only angehängt ist (siehe db.py); kicker/understat haben ihre
-- eigenen raw_payload-Tabellen in ihren jeweiligen Dateien.
CREATE TABLE IF NOT EXISTS raw_payload (
  id           INTEGER PRIMARY KEY,
  url          TEXT NOT NULL,
  kind         TEXT NOT NULL,        -- 'ligainsider' | 'ligainsider_ranking'
  fetched_at   TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  payload      TEXT NOT NULL,
  UNIQUE (url, content_hash)
);

-- Meldungen als Ereignisse, nie überschreiben (PROJECT_CONTEXT.md 5.1).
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
  annotation_id   INTEGER          -- gesetzt nach Bestätigung (verweist auf planner.annotation)
);

CREATE INDEX IF NOT EXISTS idx_meldung_verarbeitet ON meldung (verarbeitet);
CREATE INDEX IF NOT EXISTS idx_meldung_player ON meldung (player_extern);

-- Zuordnung zu kicker-IDs -- Namens-/Vereinsabgleich (LigaInsider hat keine
-- mit kicker gemeinsame ID, anders als understat), einmalig je Spieler
-- bestätigt, danach über die numerische LigaInsider-ID stabil (auch für
-- die Ranking-Tabellen unten wiederverwendbar, siehe ligainsider_ranking_ingest.py).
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

-- Ranking-Tabellen (22 Kategorien, siehe ligainsider_ranking_scraper.py) --
-- eine Zeile je Metrik-Spalte statt fester Spaltenliste, weil die Anzahl
-- kategoriespezifischer Metrik-Spalten zwischen 1 und 3 variiert (z.B.
-- 'weisse-weste' nur eine Spalte, 'tacklingquote' drei) -- so pflegt eine
-- neue Kategorie kein eigenes Tabellenschema. Rang/Einsätze/Spielminuten
-- sind dagegen in jeder Kategorie gleich benannt und bleiben deshalb feste
-- Spalten. player_extern ist dieselbe numerische LigaInsider-ID wie in
-- xref_player.externe_id (quelle='ligainsider') -- Verknüpfung zu pl-k...
-- passiert zur Lesezeit über einen Join, nicht redundant hier gespeichert.
CREATE TABLE IF NOT EXISTS ranking (
  id             INTEGER PRIMARY KEY,
  kategorie      TEXT NOT NULL,      -- z.B. 'tacklingquote', 'error', 'weisse-weste'
  liga           INTEGER NOT NULL,
  saison         TEXT NOT NULL,      -- '2024-2025'
  rang           INTEGER NOT NULL,   -- Zeilenposition, Tabelle ist vorsortiert
  player_extern  TEXT NOT NULL,      -- numerische LigaInsider-ID aus dem Link
  spieler_name   TEXT,
  team_extern    TEXT,
  position       TEXT,
  einsaetze      INTEGER,
  spielminuten   INTEGER,
  metrik_spalte  TEXT NOT NULL,      -- Spaltenüberschrift, slugifiziert
  metrik_wert    REAL,
  UNIQUE (kategorie, liga, saison, player_extern, metrik_spalte)
);

CREATE INDEX IF NOT EXISTS idx_ranking_kategorie ON ranking (kategorie, liga, saison);
CREATE INDEX IF NOT EXISTS idx_ranking_player ON ranking (player_extern);
