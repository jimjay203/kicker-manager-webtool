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
  (Annotationen, Meldungen, Kaderentwürfe, Modellvorhersagen). Entsteht beim
  ersten Start automatisch (`db.init_db()`), ist jederzeit ohne Datenverlust
  an der Ingest-Seite wegwerfbar.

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
# UND nach planner.db, Tabellen model_price_prediction/model_points_prediction)
python3 analysis_price_residuals.py
python3 analysis_points_forecast.py
```

## Struktur

```
db.py                        Verbindungsaufbau (planner.db main, kicker.db ro angehängt)
schema_planner.sql           Schema von planner.db
views.sql                    Kennzahlen als TEMP VIEWs (PROJECT_CONTEXT.md Abschnitt 8)
analysis_price_residuals.py  Preisresiduen -- log-log-OLS je Liga
analysis_points_forecast.py  Punkteprognose -- log-log-OLS je Zielliga
backend/
  main.py                    App-Setup, Router-Registrierung, GET /api/health, StaticFiles
  requirements.txt
  Dockerfile                 Multi-Stage: Node baut frontend/dist, Python liefert aus
  routers/
    players.py               Spielertabelle inkl. Kennzahlen-Views (v_kaufliste)
    squad.py                 Kader-Editor: CRUD auf Szenarien
    annotations.py           Kapitäne/Schützen/Talente etc.
    neulinge.py               Wie performen Aufsteiger/Neuzugänge in der Bundesliga?
    ingest_status.py          Datenpflege: letzter Abruf je Quelle, Trigger-Platzhalter
    news_queue.py              Meldungen-Prüfliste (LigaInsider)
frontend/
  src/
    api.ts                    Typisierte fetch()-Wrapper + Formatierhelfer
    theme.ts                   Light/Dark/System, localStorage-persistiert
    sidebarCollapsed.ts         Seitenleiste ein-/ausklappbar, localStorage-persistiert
    aktiverEntwurf.ts            Aktiver Kaderentwurf über Seiten hinweg (localStorage)
    useCssVar.ts                 CSS-Custom-Property zur Laufzeit lesen (für Chart.js)
    Icon.tsx                      Material-Symbols-Icon (self-hosted, keine CDN)
    charts/                        ScatterChart, HorizontalBarChart (Chart.js)
    Sidebar.tsx / TopBar.tsx / Layout.tsx
    pages/                          Spieler, Kader, Neulinge, Meldungen, Datenpflege (react-router)
data/                         kicker.db, planner.db -- nie versioniert (.gitignore)
```

## Stand & Ausbau

Ziel ist die vollständige Ablösung von `kicker-manager`. Bereits portiert:
Spielertabelle mit Preisresiduum/Punkteprognose, Kader-Editor mit "Zum
Entwurf hinzufügen", Annotationen, Seite "Neulinge" (Aufsteiger-/
Neuzugangsanalyse). Noch offen, in Reihenfolge der Priorität: Seite
"Vereine", Kaderbau-Solver + Bootstrap-Simulator (`kmgr.optimizer.*`),
Seite "Datenstand"/Regelprüfung, LigaInsider-Scraper, kicker-/
understat-Ingest (niedrigste Priorität -- `data/kicker.db` ist bereits
vollständig befüllt, kein akuter Funktionsverlust).
