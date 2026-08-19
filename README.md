# kicker-Managerspiel -- Kaderplanungs-Webtool

Soll `kicker-manager` (das ursprüngliche Repo) vollständig ablösen -- läuft
in aktivem Ausbau. Fachliche Grundlage ausschließlich
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) (Kopie aus dem Ingest-Repo, siehe
"Zwei Datenbanken" unten) -- dieses README regelt nur das technische Gerüst.

Tech-Stack-Zuschnitt aus dem Referenzprojekt `health-dashboard` übernommen:
FastAPI + rohes `sqlite3` (kein ORM) + React/Vite/TypeScript (kein
CSS-Framework) + Chart.js, ein Docker-Service, ein Prozess liefert API und
Frontend gemeinsam aus. Bewusste Abweichungen: zwei getrennte SQLite-Dateien
statt einer, kein Auto-Sync-Hintergrundprozess, kein LLM-Layer, React-Router
von Anfang an (mehr als zwei Ansichten), eigene Design-Sprache.

## Zwei Datenbanken -- Abnahmekriterium, keine Stilfrage

- **`data/kicker.db`** -- Ergebnis der externen Ingest-Pipeline (Repo
  `kicker-manager`, siehe PROJECT_CONTEXT.md Abschnitt 2). Dieses Webtool
  öffnet sie **ausschließlich lesend**, erzwungen über SQLite-URI `mode=ro`
  (siehe `db.py`) -- nicht nur Konvention, ein Schreibversuch schlägt
  technisch fehl. Diese Datei muss vor dem ersten Start vorhanden sein; sie
  wird von diesem Repo nie selbst erzeugt.
- **`data/planner.db`** -- alles, was dieses Webtool selbst schreibt
  (Annotationen, Meldungen, Kaderentwürfe, Modellvorhersagen,
  Simulationsläufe). Entsteht beim ersten Start automatisch
  (`db.init_db()`), ist jederzeit ohne Datenverlust an der Ingest-Seite
  wegwerfbar.

Kennzahlen-Views (`views.sql`) verbinden beide Dateien zur Abfragezeit als
`TEMP VIEW` -- nie als persistente View, siehe Kommentar in `db.py` für die
real aufgetretene Falle, die das verhindert.

## Setup (lokal, ohne Docker)

```bash
# kicker.db muss vorher vorhanden sein, z. B. aus dem Ingest-Repo kopiert:
cp /pfad/zum/kicker-manager-repo/data/kicker.db data/kicker.db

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
`kicker.db` muss dort vor dem ersten Start liegen (siehe oben).

## Kommandos

```bash
# Preisresiduen + Punkteprognose (Batch-Jobs, schreiben CSV nach exports/
# UND nach planner.db, Tabellen model_price_prediction/model_points_prediction --
# Voraussetzung für Residuum/Prognose auf der Spielerseite und für den
# Kaderbau-Solver)
python3 analysis_price_residuals.py
python3 analysis_points_forecast.py

# LigaInsider-Pipeline (vier Stufen, PROJECT_CONTEXT.md 5.1) -- Sammeln
# und Extrahieren als eigene Skripte, Bestätigen zusätzlich über die API
# (Seite "Meldungen")
python3 ligainsider_scraper.py --liga 1
python3 ligainsider_extract.py --liga 1
python3 ligainsider_confirm.py --list
python3 ligainsider_confirm.py --accept <meldung_id> --player pl-k...
```

## Struktur

```
db.py                        Verbindungsaufbau (planner.db main, kicker.db ro angehängt)
schema_planner.sql           Schema von planner.db
views.sql                    Kennzahlen als TEMP VIEWs (PROJECT_CONTEXT.md Abschnitt 8)
analysis_price_residuals.py  Preisresiduen -- log-log-OLS je Liga
analysis_points_forecast.py  Punkteprognose -- log-log-OLS je Zielliga
optimizer_squad_solver.py    Kader-MILP (PuLP) -- budget-/quotenbeschränkt, n Alternativen
optimizer_simulator.py       Bootstrap-Simulator -- beste zulässige Elf je simuliertem Spieltag
ligainsider_scraper.py       Sammeln -- Rohpayload nach planner.raw_payload
ligainsider_extract.py       Extrahieren + Vorschlagen -- Zeilen nach planner.meldung
ligainsider_confirm.py       Bestätigen -- suggest_matches()/accept(), von news_queue.py genutzt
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
    ingest_status.py            Datenpflege: Quellen, Regelprüfung, Modellgüte, Trigger-Platzhalter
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
data/                         kicker.db, planner.db -- nie versioniert (.gitignore)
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

Noch offen: **kicker-/understat-Ingest** -- niedrigste Priorität, weil
`data/kicker.db` bereits vollständig befüllt ist (21 Saisons, Liga 1-3) und
kein akuter Funktionsverlust besteht. Wird erst relevant, sobald neue
Spieltage nachgezogen werden müssen; bis dahin bleibt `kicker.db` aus dem
`kicker-manager`-Repo einzuspielen (siehe "Setup" oben).
