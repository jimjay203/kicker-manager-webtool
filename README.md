# kicker-Managerspiel -- Kaderplanungs-Webtool

Grundgerüst für die Kaderplanung 2026/27. Fachliche Grundlage ausschließlich
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) (Kopie aus dem Ingest-Repo, siehe
"Zwei Datenbanken" unten) -- dieses README regelt nur das technische Gerüst.

Tech-Stack-Zuschnitt aus dem Referenzprojekt `health-dashboard` übernommen:
FastAPI + rohes `sqlite3` (kein ORM) + React/Vite/TypeScript (kein
CSS-Framework) + Chart.js, ein Docker-Service, ein Prozess liefert API und
Frontend gemeinsam aus. Bewusste Abweichungen: zwei getrennte SQLite-Dateien
statt einer, kein Auto-Sync-Hintergrundprozess, kein LLM-Layer, React-Router
von Anfang an (mehr als zwei Ansichten), eigene Design-Sprache.

## Zwei Datenbanken -- Abnahmekriterium, keine Stilfrage

- **`data/kicker.db`** -- Ergebnis der externen Ingest-Pipeline (separates
  Repo, siehe PROJECT_CONTEXT.md Abschnitt 2). Dieses Webtool öffnet sie
  **ausschließlich lesend**, erzwungen über SQLite-URI `mode=ro` (siehe
  `db.py`) -- nicht nur Konvention, ein Schreibversuch schlägt technisch
  fehl. Diese Datei muss vor dem ersten Start vorhanden sein; sie wird von
  diesem Repo nie selbst erzeugt.
- **`data/planner.db`** -- alles, was dieses Webtool selbst schreibt
  (Annotationen, Meldungen, Kaderentwürfe). Entsteht beim ersten Start
  automatisch (`db.init_db()`), ist jederzeit ohne Datenverlust an der
  Ingest-Seite wegwerfbar.

Kennzahlen-Views (`views.sql`) verbinden beide Dateien zur Abfragezeit als
`TEMP VIEW` -- nie als persistente View, siehe Kommentar in `db.py` für die
real aufgetretene Falle, die das verhindert.

## Setup (lokal, ohne Docker)

```bash
# kicker.db muss vorher vorhanden sein, z. B. aus dem Ingest-Repo kopiert:
cp /pfad/zum/ingest-repo/data/kicker.db data/kicker.db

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

## Struktur

```
db.py                 Verbindungsaufbau (planner.db main, kicker.db ro angehängt)
schema_planner.sql    Schema von planner.db
views.sql             Kennzahlen als TEMP VIEWs (PROJECT_CONTEXT.md Abschnitt 8)
backend/
  main.py             App-Setup, Router-Registrierung, GET /api/health, StaticFiles
  requirements.txt
  Dockerfile           Multi-Stage: Node baut frontend/dist, Python liefert aus
  routers/
    players.py          Spielertabelle inkl. Kennzahlen-Views
    squad.py             Kader-Editor: CRUD auf Szenarien
    annotations.py       Kapitäne/Schützen/Talente etc.
    ingest_status.py     Datenpflege: letzter Abruf je Quelle, Trigger-Platzhalter
    news_queue.py         Meldungen-Prüfliste (LigaInsider)
frontend/
  src/
    api.ts               Typisierte fetch()-Wrapper + Formatierhelfer
    theme.ts              Light/Dark/System, localStorage-persistiert
    sidebarCollapsed.ts    Seitenleiste ein-/ausklappbar, localStorage-persistiert
    useCssVar.ts           CSS-Custom-Property zur Laufzeit lesen (für Chart.js)
    Icon.tsx                Material-Symbols-Icon (self-hosted, keine CDN)
    Sidebar.tsx / TopBar.tsx / Layout.tsx
    pages/                  Spieler, Kader, Meldungen, Datenpflege (react-router)
data/                  kicker.db, planner.db -- nie versioniert (.gitignore)
```

## Nicht gebaut (separate Aufträge, siehe PROJECT_CONTEXT.md Stufen 3-5)

Simulator, Optimierer, LigaInsider-Scraper-Logik selbst, understat-Ingest.
Die betroffenen Endpunkte (`ingest_status.py` Trigger, `news_queue.py`
Datenquelle) sind als funktionierende Platzhalter angelegt -- Struktur und
Status-Polling-Muster stehen, die eigentliche Abruflogik fehlt bewusst.
