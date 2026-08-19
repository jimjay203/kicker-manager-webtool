"""FastAPI-Anwendung -- Kaderplanungs-Webtool.

Fachliche Grundlage ausschließlich PROJECT_CONTEXT.md (Repo-Root). Dieses
Modul ist bewusst dünn: App-Setup, Router-Registrierung, Health-Check,
Auslieferung des gebauten Frontends.

Kein Auto-Sync-Hintergrundprozess (anders als im Referenzprojekt
health-dashboard) -- Datenabrufe laufen On-Demand über die Oberfläche, nicht
als Dauerschleife, siehe routers/ingest_status.py.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import db
from routers import annotations, ingest_status, neulinge, news_queue, players, spieltag, squad, vereine


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Kaderplanung-API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Vite-Devserver
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


for router in (players.router, squad.router, annotations.router, ingest_status.router, news_queue.router, neulinge.router, vereine.router, spieltag.router):
    app.include_router(router)

# Produktivbetrieb: das gebaute Frontend liegt unter ./static (siehe
# Dockerfile, Node-Stage kopiert frontend/dist dorthin) und wird von hier aus
# ausgeliefert -- ein Prozess, ein Port, kein separater Nginx-Container. In
# der Entwicklung existiert ./static nicht; dann läuft das Frontend über
# `npm run dev` mit Proxy auf /api (siehe frontend/vite.config.ts).
STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        candidate = STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(STATIC_DIR / "index.html")
