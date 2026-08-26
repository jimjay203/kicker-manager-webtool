#!/usr/bin/env python3
"""Talent-Annotationen für die Kadertiefe -- alle Liga-1-Spieler 2026/27, die
nach annotate_startelf_ligainsider.py und der gezielten Nachprüfung noch ohne
Einschätzung sind.

Warum das nötig ist: eine fehlende Annotation ist keine neutrale Aussage.
analysis_points_forecast.py fällt für Debütanten und Aufsteiger ohne
Annotation auf die UNBEDINGTE Marktwert-Basislinie zurück und für Torhüter
auf die Übergangsregression, die für diese Position systematisch zu tief
liegt (siehe Kommentar dort). Wer keine Annotation hat, bekommt damit still
eine Einschätzung -- nur eine, die niemand geprüft hat.

Warum trotzdem nicht pauschal 'rotation': P_STARTELF['rotation'] = 0,40 ist
für einen dritten Torhüter oder einen 0,5-Mio.-Ergänzungsspieler viel zu
hoch. Gemessen hebt eine 'rotation'-Annotation einen 0,8-Mio.-Torhüter von
5 auf 29 erwartete Punkte -- das wäre eine Aufwertung durch Nichtwissen.
Die Einstufung richtet sich deshalb nach der tatsächlichen Rolle:

  Torhüter Nr. 2 im Verein        rotation           spielt bei Ausfall des Stammkeepers
  Torhüter Nr. 3 und tiefer       abgeschlagen       kommt regulär nicht zum Einsatz
  Feldspieler, 15-23 Starts 25/26 rotation (K 45)    Rotationsspieler; niedrige Konfidenz,
                                                     weil die Startelfprognose nur eine
                                                     Momentaufnahme des 1. Spieltags ist
  Feldspieler, 1-14 Starts 25/26  rotation (K 50)    Ergänzungsspieler mit Einsatzzeit
  Feldspieler, 0 Starts, >=1,5 Mio. neuzugang_unklar Zugang ohne Liga-1-Historie, dessen
                                                     Rolle die Prognose nicht ausweist
  Feldspieler, 0 Starts, <1,5 Mio. abgeschlagen      Kadertiefe ohne Einsatzperspektive

Grenze der Methode: die Startelfprognosen sind der Stand des 1. Spieltags.
Wer dort fehlt, kann sich die Position im Saisonverlauf erspielen. Deshalb
liegen die Konfidenzen hier durchweg bei 45-65 und nicht höher.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import db
from analysis_gesamteinschaetzung import QUALITATIV_DELTA

HEUTE = date.today().isoformat()
QUELLE = ("Abgeleitet aus der LigaInsider-Startelfprognose zum 1. Spieltag 2026/27 "
          "(26.08.2026) und den kicker-Startelfeinsaetzen 2025/26")


def einstufung(spieler: dict, tw_rang: int | None) -> tuple[str, int, str]:
    if spieler["position"] == "GOALKEEPER":
        if tw_rang == 2:
            return ("rotation", 60,
                    "Zweiter Torhueter des Vereins - kommt bei Ausfall des Stammkeepers zum Einsatz.")
        return ("abgeschlagen", 65,
                f"Torhueter Nr. {tw_rang} des Vereins - regulaer ohne Einsatzperspektive.")

    starts = spieler["starts25"]
    if starts >= 15:
        return ("rotation", 45,
                f"{starts} Startelfeinsaetze 2025/26, steht aber nicht in der Startelfprognose zum "
                "1. Spieltag. Niedrige Konfidenz: die Prognose ist eine Momentaufnahme.")
    if starts >= 1:
        return ("rotation", 50,
                f"{starts} Startelfeinsaetze 2025/26; Ergaenzungsspieler ohne Platz in der "
                "Startelfprognose.")
    if spieler["market_value"] >= 1_500_000:
        return ("neuzugang_unklar", 50,
                "Kein Liga-1-Startelfeinsatz 2025/26 und nicht in der Startelfprognose, aber "
                f"{spieler['market_value']/1e6:.1f} Mio. Marktwert - Rolle offen.")
    return ("abgeschlagen", 55,
            "Kein Liga-1-Startelfeinsatz 2025/26, nicht in der Startelfprognose, "
            f"{spieler['market_value']/1e6:.1f} Mio. Marktwert - Kadertiefe.")


def main() -> None:
    conn = db.get_connection()
    now = datetime.now(timezone.utc).isoformat()

    offen = [dict(r) for r in conn.execute(
        """
        SELECT k.player_id, k.name, k.team_name, k.position, k.market_value,
               (SELECT COUNT(*) FROM kicker.player_match pm
                  JOIN kicker.match m ON m.match_id = pm.match_id
                  JOIN kicker.season s ON s.season_id = m.season_id
                WHERE pm.player_id = k.player_id AND s.jahr = 2025 AND s.liga = 1
                  AND pm.status = 'STARTER') AS starts25
        FROM kader_kandidat k
        LEFT JOIN annotation a ON a.entity_id = k.player_id
             AND a.schluessel = 'talent' AND a.gueltig_bis IS NULL
        WHERE k.season_id = 'se-k00012026' AND a.wert IS NULL
        """
    )]

    # Torwart-Rangfolge je Verein über den GESAMTEN Kader, nicht nur über die
    # offenen Fälle -- sonst waere der zweite offene Torhueter faelschlich
    # "Nr. 1". Rang nach Startelfeinsaetzen, bei Gleichstand nach Marktwert;
    # der Stammkeeper aus torwart_trio bekommt Rang 1 zugewiesen.
    tw_rang: dict[str, int] = {}
    for team in {s["team_name"] for s in offen if s["position"] == "GOALKEEPER"}:
        alle = [dict(r) for r in conn.execute(
            """
            SELECT k.player_id, k.market_value,
                   (SELECT COUNT(*) FROM kicker.player_match pm
                      JOIN kicker.match m ON m.match_id = pm.match_id
                      JOIN kicker.season s ON s.season_id = m.season_id
                    WHERE pm.player_id = k.player_id AND s.jahr = 2025 AND s.liga = 1
                      AND pm.status = 'STARTER') AS starts25,
                   (SELECT 1 FROM torwart_trio t WHERE t.stamm_player_id = k.player_id
                      AND t.season_id = k.season_id) AS ist_stamm
            FROM kader_kandidat k
            WHERE k.season_id = 'se-k00012026' AND k.position = 'GOALKEEPER' AND k.team_name = ?
            """, (team,))]
        alle.sort(key=lambda g: (-(g["ist_stamm"] or 0), -g["starts25"], -g["market_value"]))
        for i, g in enumerate(alle, start=1):
            tw_rang[g["player_id"]] = i

    verteilung: dict[str, int] = {}
    for s in offen:
        wert, konf, notiz = einstufung(s, tw_rang.get(s["player_id"]))
        if wert not in QUALITATIV_DELTA:
            raise ValueError(f"Unbekannter wert '{wert}'")
        verteilung[wert] = verteilung.get(wert, 0) + 1
        conn.execute(
            "UPDATE annotation SET gueltig_bis = ? WHERE entity_typ = 'player' AND entity_id = ? "
            "AND schluessel = 'talent' AND gueltig_bis IS NULL", (HEUTE, s["player_id"]))
        conn.execute(
            "INSERT INTO annotation (entity_typ, entity_id, schluessel, wert, konfidenz, "
            "gueltig_ab, quelle, notiz, erfasst_am) VALUES ('player', ?, 'talent', ?, ?, ?, ?, ?, ?)",
            (s["player_id"], wert, konf, HEUTE, QUELLE, notiz, now))

    conn.commit()
    print(f"{len(offen)} Kadertiefe-Annotationen geschrieben:")
    for wert, n in sorted(verteilung.items(), key=lambda kv: -kv[1]):
        print(f"  {wert:22s} {n:4d}")
    conn.close()


if __name__ == "__main__":
    main()
