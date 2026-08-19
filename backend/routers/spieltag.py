"""Seite "Spieltag" -- Welche Elf stelle ich auf?

Erst ab dem 28.08.2026 sinnvoll (Saisonstart). Vor Saisonstart gibt es keine
Aufstellungen zu bewerten -- der Endpunkt existiert bereits, damit das
Frontend seinen Leer-Zustand bauen kann, ohne später eine neue Route zu
brauchen. Aufstellungslogik selbst ist nicht Teil dieses Auftrags.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter

router = APIRouter(prefix="/api/spieltag", tags=["spieltag"])

SAISONSTART = date(2026, 8, 28)


@router.get("")
def spieltag(nummer: int | None = None, szenario_id: int | None = None):
    heute = date.today()
    if heute < SAISONSTART:
        return {
            "verfuegbar": False,
            "grund": f"Die Saison beginnt am {SAISONSTART.strftime('%d.%m.%Y')}. "
                     "Diese Seite wird ab dem 1. Spieltag nutzbar.",
        }
    return {"verfuegbar": True, "nummer": nummer, "hinweis": "Noch nicht implementiert"}
