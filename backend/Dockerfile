# Multi-Stage-Build: Stage 1 baut das React/Vite-Frontend, Stage 2 ist das
# eigentliche FastAPI-Backend, das die gebauten Frontend-Dateien selbst über
# StaticFiles ausliefert (kein separater Nginx-Container). Build-Context ist
# der Repo-Root (siehe docker-compose.yml "context: ."), damit db.py und die
# SQL-Schemadateien aus dem Root mit in dieses Image kopiert werden können.

FROM node:20-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.12-slim
WORKDIR /app

RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Root-Level-Fachlogik (db.py) und die SQL-Schemadateien landen unverändert
# neben main.py, damit "import db" ohne jede Anpassung funktioniert -- exakt
# das Referenzprojekt-Muster (health-dashboard/backend/Dockerfile). Bewusst
# "*.py"/"*.sql" statt einzelner Dateinamen, robuster gegenüber wachsenden
# Root-Modulen. PROJECT_CONTEXT.md wird nicht mitkopiert (reine Doku, zur
# Laufzeit nicht gebraucht).
COPY *.py .
COPY *.sql .
COPY backend/ .
COPY --from=frontend-build /frontend/dist ./static

EXPOSE 8000

HEALTHCHECK CMD curl --fail http://localhost:8000/api/health || exit 1

ENTRYPOINT ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
