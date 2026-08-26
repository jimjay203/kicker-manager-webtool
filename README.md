# kicker-Managerspiel -- Kaderplanungs-Webtool

Soll `kicker-manager` (das ursprüngliche Repo) vollständig ablösen -- läuft
in aktivem Ausbau. Fachliche Grundlage ausschließlich
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) (Kopie aus dem Ingest-Repo, siehe
"Vier Datenbanken" unten) -- dieses README regelt nur das technische Gerüst.

Tech-Stack-Zuschnitt aus dem Referenzprojekt `health-dashboard` übernommen:
FastAPI + rohes `sqlite3` (kein ORM) + React/Vite/TypeScript (kein
CSS-Framework) + Chart.js, ein Docker-Service, ein Prozess liefert API und
Frontend gemeinsam aus. Bewusste Abweichungen: vier getrennte SQLite-Dateien
statt einer, kein Auto-Sync-Hintergrundprozess, kein LLM-Layer, React-Router
von Anfang an (mehr als zwei Ansichten), eigene Design-Sprache.

## Vier Datenbanken -- Abnahmekriterium, keine Stilfrage

- **`data/kicker.db`** -- wird von `kicker_ingest.py` befüllt (portiert aus
  dem ehemals separaten Repo `kicker-manager`, siehe PROJECT_CONTEXT.md
  Abschnitt 2, das Repo entfällt), per CLI oder über die Datenpflege-Seite
  (Button "kicker aktualisieren" -> `/api/ingest-status/trigger`). Vor
  jedem Lauf sichert `kicker_ingest_safety.py` die Datei
  (`data/backups/`) und prüft, ob ein Rückgang der Werte der erwartete
  Vorsaison->Live-Umbruch ist oder ein kaputter Abruf -- im Zweifelsfall
  wird nichts geschrieben (`--force` erzwingt trotzdem). Der laufende
  Webprozess selbst öffnet die Datei trotzdem **ausschließlich lesend**,
  erzwungen über SQLite-URI `mode=ro` (siehe `db.py`) -- nicht nur
  Konvention, ein Schreibversuch aus dem Anfrage-Pfad schlägt technisch
  fehl. Diese Datei muss vor dem ersten Start einmal befüllt sein (siehe
  "Setup" unten).
- **`data/planner.db`** -- ausschließlich echte Handeingaben (Annotationen,
  Kaderentwürfe) plus gecachte Modell-/Simulationsläufe. Entsteht beim
  ersten Start automatisch (`db.init_db()`), ist jederzeit ohne
  Datenverlust an der Ingest-Seite wegwerfbar.
- **`data/understat.db`** -- selbst-tragend für alles understat-Bezogene:
  granulare Rohdaten pro Spiel/Spieler (Kader-Zeilen, Schüsse) aus
  `understat/json/*.json` (`understat_ingest.py`) UND die Saison-Aggregate +
  die Verknüpfung zu kicker-IDs, gespiegelt aus `kicker.db`
  (`understat_mirror.py` -- kicker.db bleibt dabei Ursprung, drei
  Feldgruppen dort sind aus den lokalen JSONs nicht rekonstruierbar, siehe
  `schema_understat.sql`). Vom Webprozess nur lesend angehängt (`mode=ro`,
  wie kicker.db). Fehlt sie beim Start, legt `db.py` sie leer mit Schema an.
- **`data/ligainsider.db`** -- alles, was dieses Webtool selbst von
  LigaInsider abruft: die Verletzten-/Gesperrten-Pipeline (Sammeln/
  Extrahieren/Vorschlagen/Bestätigen) und die Ranking-Tabellen (22
  Kategorien, `ligainsider_ranking_scraper.py`/`_ingest.py`), siehe
  `schema_ligainsider.sql`. Anders als kicker.db/understat.db schreibbar
  angehängt, weil der Webprozess selbst hineinschreibt (news-queue-Router
  bestätigt Meldungen zur Laufzeit).

Kennzahlen-Views (`views.sql`) verbinden mehrere Dateien zur Abfragezeit als
`TEMP VIEW` -- nie als persistente View, siehe Kommentar in `db.py` für die
real aufgetretene Falle, die das verhindert.

## Setup (lokal, ohne Docker)

```bash
# kicker.db muss vorher einmal befüllt sein -- entweder per CLI:
python3 kicker_ingest.py --liga 1 --saison 2026
# oder später über die Datenpflege-Seite im laufenden Webtool (Button
# "kicker aktualisieren"). Alle Ligen/Saisons auf einmal: ohne --liga/--saison,
# läuft dann gegen alle Einträge aus kicker_sources.toml (dauert entsprechend länger).

# Backend
cd backend && pip install -r requirements.txt && cd ..
PYTHONPATH=. uvicorn main:app --app-dir backend --reload --port 8000

# Frontend (separates Terminal, Hot-Reload, Proxy auf Port 8000)
cd frontend
npm install
npm run dev
```

## Docker

```bash
docker compose up --build
```

Startet einen Service unter `http://localhost:8000` -- API (`/api/...`) und
gebautes Frontend aus einem Prozess. `./data` wird als Volume gemountet;
`kicker.db` muss dort vor dem ersten Start liegen (siehe "Setup" oben, oder
nach dem Start über die Datenpflege-Seite befüllen).

## Kommandos

```bash
# kicker-Ingest (neue Saisons/Spieltage nachziehen; Backup + Plausibilitätsprüfung
# laufen automatisch mit, siehe kicker_ingest_safety.py) -- ohne --liga/--saison
# gegen alle Einträge in kicker_sources.toml
python3 kicker_ingest.py --liga 1 --saison 2026
python3 kicker_ingest.py --liga 1 --saison 2026 --dry-run --verbose  # nur prüfen, nichts schreiben
python3 kicker_derive_player_season.py  # Kaderlücken bei Ligawechslern nachziehen (PROJECT_CONTEXT.md Abschnitt 2)
python3 kicker_validate.py  # Regel-Audit/Konsistenzprüfungen gegen kicker.db

# Preisresiduen + Punkteprognose (Batch-Jobs, schreiben CSV nach exports/
# UND nach planner.db, Tabellen model_price_prediction/model_points_prediction --
# Voraussetzung für Residuum/Prognose auf der Spielerseite und für den
# Kaderbau-Solver)
python3 analysis_price_residuals.py
python3 analysis_points_forecast.py

# Note-Bias (PROJECT_CONTEXT.md 9.5) -- was belohnt die kicker-Note wirklich
# (Ergebnis vs. Prozessqualität), schreibt exports/note_bias_2026.csv +
# planner.model_note_bias. Braucht vorher mindestens einen Lauf der
# LigaInsider-Ranking-Pipeline (--match) für die Abwehr-/Torwart-Domain.
python3 analysis_note_bias.py

# LigaInsider-Verletzten-/Gesperrten-Pipeline (vier Stufen, PROJECT_CONTEXT.md
# 5.1) -- Sammeln und Extrahieren als eigene Skripte, Bestätigen zusätzlich
# über die API (Seite "Meldungen")
python3 ligainsider_scraper.py --liga 1
python3 ligainsider_extract.py --liga 1
python3 ligainsider_confirm.py --list
python3 ligainsider_confirm.py --accept <meldung_id> --player pl-k...

# LigaInsider-Ranking-Pipeline (22 Kategorien, Liga 1, Saisons ab 2020 --
# ~154 Abrufe, ~5 Min). --match verknüpft Ranking-Spieler ohne bestehendes
# xref_player automatisch über Namens-/Vereinsabgleich (kein Bestätigen-
# Schritt wie bei Meldungen, siehe PROJECT_CONTEXT.md 9.5) -- läuft am Ende
# von main() automatisch mit, --match allein wiederholt nur das Matching.
# Auch als ein Button "LigaInsider-Ranking aktualisieren" über die
# Datenpflege-Seite (Sammeln + Parsen + Matching in einem Lauf).
python3 ligainsider_ranking_scraper.py
python3 ligainsider_ranking_ingest.py
python3 ligainsider_ranking_ingest.py --match

# understat-Ingest (Spiel-/Schussebene aus understat/json/, schreibt nach
# data/understat.db) -- --validate prüft nur gegen kicker.understat_player_season,
# schreibt nichts
python3 understat_ingest.py
python3 understat_ingest.py --validate

# understat-Spiegel (Saison-Aggregate + kicker-Verknüpfung aus kicker.db
# nach data/understat.db, macht understat.db selbst-tragend)
python3 understat_mirror.py
```

## Struktur

```
db.py                        Verbindungsaufbau (planner.db main, kicker.db + understat.db ro, ligainsider.db rw angehängt)
schema_planner.sql           Schema von planner.db
schema_kicker.sql            Schema von kicker.db (portiert aus kicker-manager)
schema_understat.sql         Schema von understat.db (Spiel-/Schussebene + gespiegelte Saison-Aggregate/xref)
schema_ligainsider.sql       Schema von ligainsider.db (raw_payload, meldung, xref_player/team, ranking)
views.sql                    Kennzahlen als TEMP VIEWs (PROJECT_CONTEXT.md Abschnitt 8)
kicker_ingest.py             kicker.db-Ingest (Saison-/Spieltagsdateien), portiert aus kicker-manager
kicker_ingest_safety.py      Backup vor jedem Lauf + Plausibilitätsprüfung (Vorsaison-Spiegel vs. kaputter Abruf), auch für LigaInsider-Backups genutzt
kicker_derive_player_season.py  Kaderlücken bei Ligawechslern nachziehen (player_season aus player_match abgeleitet)
kicker_validate.py           Regel-Audit/Konsistenzprüfungen gegen kicker.db, CLI-only
kicker_sources.toml          Quellkonfiguration für kicker_ingest.py (Liga/Saison -> URL)
analysis_price_residuals.py  Preisresiduen -- log-log-OLS je Liga
analysis_points_forecast.py  Punkteprognose -- log-log-OLS je Zielliga
analysis_note_bias.py        Note-Bias -- Ergebnis- vs. Prozessqualität, drei Domain-Modelle (OLS)
optimizer_squad_solver.py    Kader-MILP (PuLP) -- budget-/quotenbeschränkt, n Alternativen
optimizer_simulator.py       Bootstrap-Simulator -- beste zulässige Elf je simuliertem Spieltag
ligainsider_scraper.py       Sammeln (Verletzte/Gesperrte) -- Rohpayload nach ligainsider.raw_payload
ligainsider_extract.py       Extrahieren + Vorschlagen -- Zeilen nach ligainsider.meldung
ligainsider_confirm.py       Bestätigen -- suggest_matches()/accept(), von news_queue.py genutzt
ligainsider_ranking_scraper.py  Sammeln -- 22 Ranking-Kategorien, Rohpayload nach ligainsider.raw_payload
ligainsider_ranking_ingest.py   Parsen -> ligainsider.ranking, --match verknüpft mit pl-k... (name+verein_auto)
understat_ingest.py          understat/json/*.json -> understat.db (Spiel-/Schussebene), --validate
understat_mirror.py          kicker.db -> understat.db (Saison-Aggregate + xref_player/xref_team)
backend/
  main.py                    App-Setup, Router-Registrierung, GET /api/health, StaticFiles
  requirements.txt
  Dockerfile                 Multi-Stage: Node baut frontend/dist, Python liefert aus
  routers/
    players.py               Spielertabelle inkl. Kennzahlen-Views (v_kaufliste)
    squad.py                 Kader-Editor: CRUD, Solver-Vorschlag, Simulation
    annotations.py           Kapitäne/Schützen/Talente etc.
    neulinge.py               Wie performen Aufsteiger/Neuzugänge in der Bundesliga?
    vereine.py                 Weiße-Weste-Quote, Tore, xGA, xpts-Differenz je Verein
    ingest_status.py            Datenpflege: Quellen, Regelprüfung, Modellgüte, echter Trigger (kicker/LigaInsider, Hintergrund-Thread)
    news_queue.py                 Meldungen-Prüfliste (LigaInsider)
    spieltag.py                    Platzhalter, erst ab Saisonstart 28.08.2026 nutzbar
frontend/
  src/
    api.ts                    Typisierte fetch()-Wrapper + Formatierhelfer
    theme.ts                   Light/Dark/System, localStorage-persistiert
    sidebarCollapsed.ts         Seitenleiste ein-/ausklappbar, localStorage-persistiert
    aktiverEntwurf.ts            Aktiver Kaderentwurf über Seiten hinweg (localStorage)
    useCssVar.ts                 CSS-Custom-Property zur Laufzeit lesen (für Chart.js)
    Icon.tsx                      Material-Symbols-Icon (self-hosted, keine CDN)
    charts/                        ScatterChart, HorizontalBarChart, Histogram (Chart.js)
    Sidebar.tsx / TopBar.tsx / Layout.tsx
    pages/                          Spieler, Kader, Spieltag, Neulinge, Vereine, Meldungen,
                                     Datenpflege (react-router)
data/                         kicker.db, planner.db, understat.db, ligainsider.db -- nie versioniert (.gitignore)
understat/json/                Rohe understat-JSONs je Spiel -- Quelle für understat_ingest.py, nie versioniert
```

## Stand & Ausbau

Ziel ist die vollständige Ablösung von `kicker-manager`. Alle sieben Seiten
sind portiert und mit echten Daten (Docker-Container, `docker compose up`)
verifiziert: Spielertabelle mit Preisresiduum/Punkteprognose, Kader-Editor
mit Solver-Vorschlag (MILP) und Bootstrap-Simulation, "Zum Entwurf
hinzufügen" direkt aus der Spielertabelle, Annotationen, Seite "Neulinge"
(Aufsteiger-/Neuzugangsanalyse), Seite "Vereine", Datenpflege inkl.
Regelprüfung und Modellgüte, Spieltag-Platzhalter, LigaInsider-Pipeline
(Sammeln/Extrahieren/Vorschlagen/Bestätigen, gegen die echte Seite
getestet).

**kicker.db-Ingest ist jetzt in diesem Repo** (`kicker_ingest.py` +
`kicker_ingest_safety.py` + `kicker_derive_player_season.py` +
`kicker_validate.py`, portiert aus `kicker-manager`, das Repo entfällt
damit vollständig) -- aktualisierbar per CLI oder über die
Datenpflege-Seite (Buttons "kicker aktualisieren" / "LigaInsider sammeln"
/ "LigaInsider extrahieren" / "LigaInsider-Ranking aktualisieren",
`backend/routers/ingest_status.py`). Jeder Lauf sichert vorher die
betroffene Datei (`data/backups/`); bei kicker verhindert eine
Plausibilitätsprüfung, dass der bekannte Vorsaison-Spiegel-Umbruch
(PROJECT_CONTEXT.md Abschnitt 2) mit einem kaputten/unvollständigen
Abruf verwechselt und stillschweigend committet wird.

Der granulare **understat-Ingest** (Spieler-pro-Spiel + Schüsse,
`understat_ingest.py` -> `data/understat.db`, TEMP-Views `v_us_*` in
`views.sql`) ist erledigt und unabhängig vom obigen Punkt nutzbar.
`understat.db` ist inzwischen zusätzlich **selbst-tragend**
(`understat_mirror.py` spiegelt Saison-Aggregate + kicker-Verknüpfung aus
`kicker.db` dorthin) -- alle Views, die understat mit kicker-IDs verknüpfen,
lesen jetzt ausschließlich aus `understat.*`, nicht mehr aus
`kicker.xref_player`/`kicker.xref_team`.

Die **LigaInsider-Verletzten-/Gesperrten-Pipeline ist in eine eigene Datei
umgezogen** (`data/ligainsider.db`, vorher Teil von `planner.db`) --
`planner.db` enthält jetzt ausschließlich echte Handeingaben plus
Modell-Cache. Zusätzlich neu: die **Ranking-Pipeline** (22 Kategorien --
Tacklingquote, Zweikampfquote, Fehler vor Schuss/Gegentor, Weiße Weste,
Paraden, u. a. -- `ligainsider_ranking_scraper.py`/`_ingest.py` ->
`ligainsider.ranking`), Liga 1, Saisons 2020/21-2026/27. Kein
UI, kein Vorschlag/Bestätigen-Workflow für Ranking-Spieler ohne bestehendes
`xref_player`-Match -- bewusst nur Ingest + SQL in diesem Durchlauf.
