#!/usr/bin/env python3
"""Talent-Annotationen aus den LigaInsider-Startelfprognosen zum 1. Spieltag
2026/27 (Stand 26.08.2026).

Warum als eigener Batch-Job und nicht per Hand über annotate_talent.py:
Genau die handgetippten Kandidatenlisten waren in dieser Session die
Fehlerquelle -- erst bei den Torwart-Trios (5 von 18 geprüft), dann bei den
Annotationen selbst, wo die annotierten Spieler zufällig davon abhingen, wen
ich gerade angesehen hatte. Die Prognosen liegen deshalb hier vollständig
und pro Verein vor, und die Zuordnung zu player_ids passiert über eine
Namensfunktion mit Vereinsbeschränkung, nicht über getippte IDs.

Die Annotation entscheidet in analysis_points_forecast.py mit darüber, ob ein
Spieler über die Stammspieler-Basislinie oder über die Übergangsregression
läuft (Torhüter, Aufsteiger, Teilzeitspieler). Für alle übrigen Spieler geht
sie über QUALITATIV_DELTA in analysis_gesamteinschaetzung.py ein.

Einstufung:
  gesetzt                 in der prognostizierten Startelf
  aufwaerts               erste Alternative / ausdrücklich als Bankoption genannt
  rotation                im Kader, aber weder Startelf noch benannte Alternative
  verletzt_laengerfristig Ausfall über zwei Monate
  abgeschlagen            ohne Perspektive auf Einsatzzeit

Konfidenz: 80 für eine unstrittige Startelfnennung, 65 wenn LigaInsider den
Spieler als angeschlagen führt oder ein Positionsduell offen ist, 55 für
Alternativen.
"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timezone

import db
from analysis_gesamteinschaetzung import QUALITATIV_DELTA

HEUTE = date.today().isoformat()
QUELLE = "LigaInsider, voraussichtliche Aufstellung 1. Spieltag 2026/27, abgerufen 26.08.2026"

# Verein -> (Startelf, Alternativen/Bank, {Name: (Einstufung, Konfidenz, Notiz)})
# Der dritte Eintrag überschreibt die Startelf-/Bank-Einordnung für Spieler
# mit Sonderlage (Verletzung, offenes Duell, angeschlagen).
PROGNOSEN: dict[str, dict] = {
    "Bayern München": {
        "startelf": ["Neuer", "Laimer", "Tah", "Kim", "Upamecano", "Stanisic",
                     "Bischof", "Saibari", "Kimmich", "Pavlovic",
                     "Olise", "Kane", "Diaz"],
        "bank": ["Brown", "Karl", "Guerreiro"],
        "sonder": {
            "Musiala": ("rotation", 65, "Fehlt zum Auftakt gegen Stuttgart, Rückkehr in die Startelf offen."),
            "Gnabry": ("verletzt_laengerfristig", 80, "Aufbautraining, Ausfall rund vier Monate."),
        },
    },
    "Borussia Dortmund": {
        "startelf": ["Kobel", "Gadou", "Anton", "Mane", "Bensebaini",
                     "Bellingham", "Veerman", "Sabitzer",
                     "Nmecha", "Svensson", "Guirassy"],
        "bank": ["Beier", "Ryerson", "Karetsas", "Konstantelias"],
        "sonder": {
            "Schlotterbeck": ("verletzt_laengerfristig", 75, "Fällt zum Auftakt aus, kein Startelfkandidat."),
            "Emre Can": ("verletzt_laengerfristig", 80, "Kreuzbandverletzung."),
            "Bensebaini": ("gesetzt", 65, "In der Startelf, aber als angeschlagen geführt."),
        },
    },
    "RB Leipzig": {
        "startelf": ["Vandevoordt", "Baku", "Orban", "Lukeba", "Raum",
                     "Gruda", "Seiwald", "Banzuzi", "Bakayoko", "Reitz",
                     "Nusa", "Nkunku"],
        "bank": ["Nyland"],
        "sonder": {
            "Baumgartner": ("verletzt_laengerfristig", 80, "Aufbauphase, Ausfall über zwei Monate."),
        },
    },
    "VfB Stuttgart": {
        "startelf": ["Bredlow", "Vagnoman", "Jeltsch", "Chabot", "Mittelstädt",
                     "Prömel", "Undav", "Stiller", "El Khannouss", "Führich", "Bouanani"],
        "bank": ["Demirovic", "Leweling"],
        "sonder": {
            "Seimen": ("rotation", 70, "Oberschenkelverletzung seit über einem Monat; Bredlow steht im Tor."),
            "Sauer": ("rotation", 60, "Aufbautraining nach Verletzung."),
            "Zagadou": ("verletzt_laengerfristig", 70, "Fällt mehrere Wochen aus."),
        },
    },
    "Bayer 04 Leverkusen": {
        "startelf": ["Flekken", "Vazquez", "Quansah", "Bade", "Medina",
                     "Tapsoba", "Miguel", "Fernandez", "Tillman", "Garcia",
                     "Maza", "Schick"],
        "bank": ["Moreira", "Kofane", "Palacios"],
        "sonder": {
            "Flekken": ("gesetzt", 60, "Torwartduell mit Blaswich noch offen, für den Ligastart aber Favorit."),
            "Blaswich": ("rotation", 60, "Spielte im DFB-Pokal, Duell mit Flekken offen."),
        },
    },
    "Eintracht Frankfurt": {
        "startelf": ["Zetterer", "Nkounkou", "Baum", "Koch", "Otavio",
                     "Onyedika", "Kosugi", "Amaimouni", "Doan", "Götze", "Burkardt"],
        "bank": ["Uzun", "Santos"],
        "sonder": {
            "Zetterer": ("gesetzt", 55, "Steht zum Auftakt im Tor; die Atubolu-Leihe ist bis Transferschluss 31.08. nicht vollzogen."),
            "Atubolu": ("gesetzt", 60, "Leihe nach Frankfurt eingefädelt, aber noch nicht offiziell."),
            "Collins": ("rotation", 65, "Aufbautraining, Ausfall rund drei Wochen."),
            "Doan": ("gesetzt", 65, "In der Startelf, als angeschlagen geführt."),
            "Burkardt": ("gesetzt", 65, "In der Startelf, als angeschlagen geführt."),
        },
    },
    "TSG Hoffenheim": {
        "startelf": ["Baumann", "Coufal", "Kabak", "Hajdari", "Rots",
                     "Bernardo", "De Cat", "Avdullahu", "Burger",
                     "Daghim", "Hlozek"],
        "bank": ["Moerstedt", "Conte", "Kramaric", "Asllani"],
        "sonder": {
            "Lemperle": ("rotation", 70, "Zum Auftakt gesperrt."),
        },
    },
    "Bor. Mönchengladbach": {
        "startelf": ["Nicolas", "Hashioka", "Itakura", "Leszczynski", "Diks",
                     "Ullrich", "Stöger", "Bolin", "Sander", "Honorat"],
        "bank": ["Hack", "Lidberg", "Mohya"],
        "sonder": {
            "Kleindienst": ("gesetzt", 60, "Fehlt zum Pflichtspielauftakt, gilt aber als gesetzter Mittelstürmer."),
        },
    },
    "1. FC Köln": {
        "startelf": ["Schwäbe", "Castro-Montes", "Simpson-Pusey", "Lochoshvili", "Mensah",
                     "Johannesson", "Bülter", "Okon-Engstler", "Krauß", "Thielmann",
                     "Maina", "Ache"],
        "bank": ["El Mala", "Dallinga", "Skhiri"],
        "sonder": {
            "Maina": ("gesetzt", 65, "In der Startelf, als angeschlagen geführt."),
            "Hübers": ("verletzt_laengerfristig", 85, "Knieverletzung, Ausfall über zehn Monate."),
        },
    },
    "1. FSV Mainz 05": {
        "startelf": ["Zentner", "da Costa", "Posch", "Amiri", "Lee", "Tietz"],
        "bank": ["Sano"],
        "sonder": {
            "Martel": ("rotation", 70, "Knieverletzung, Ausfall über drei Wochen."),
            "Nebel": ("rotation", 65, "Ausfall über drei Wochen."),
        },
    },
    "Werder Bremen": {
        "startelf": ["Hein", "Schmetgens", "Pieper", "Friedl", "Deman",
                     "Stage", "Lynen", "Reis", "Njinmah", "Grüll", "Füllkrug"],
        "bank": ["Chuki", "Itten"],
        "sonder": {
            "Hein": ("gesetzt", 75, "Steht nach dem Backhaus-Abgang nach Freiburg im Tor."),
        },
    },
    "SC Freiburg": {
        "startelf": ["Backhaus", "Treu", "Ginter", "Lienhart", "Günter",
                     "Makengo", "Eggestein", "Suzuki", "Engelhardt", "Beste", "Matanovic"],
        "bank": ["Grifo", "Scherhant"],
        "sonder": {
            "Backhaus": ("gesetzt", 85, "Als neue Nummer eins aus Bremen geholt, ersetzt Atubolu."),
            "Yamamoto": ("rotation", 65, "Trainingsrückstand, nicht in der Startelf."),
            "Muslija": ("verletzt_laengerfristig", 85, "Kreuzbandriss, Ausfall über vier Monate."),
        },
    },
    "Hamburger SV": {
        "startelf": ["Heuer Fernandes", "Capaldo", "Bornauw", "Torunarigha", "Nandja",
                     "Jatta", "Lokonga", "Remberg", "Adeline", "Philippe", "Daka"],
        "bank": ["Moffi"],
        "sonder": {
            "Dompé": ("rotation", 70, "Nicht im Kader."),
        },
    },
    "FC Augsburg": {
        "startelf": ["Dahmen", "Matsima", "Gouweleeuw", "Banks", "Brackelmann",
                     "Wolf", "Massengo", "Rieder", "Behrens", "Kade", "Gregoritsch"],
        "bank": ["Fellhauer"],
        "sonder": {
            "Gouweleeuw": ("gesetzt", 60, "In der Startelf, als fraglich geführt; Fellhauer wäre die Alternative."),
            "Mounié": ("rotation", 70, "Aufbautraining, Ausfall über drei Wochen."),
        },
    },
    "1. FC Union Berlin": {
        "startelf": ["Rönnow", "Juranovic", "Van Den Bosch", "Querfeld", "Rothe",
                     "Khedira", "Aebischer", "Schäfer", "Jeong", "Latte Lath"],
        "bank": ["Kemlein", "Burcu", "Ansah"],
        "sonder": {
            "Markgraf": ("verletzt_laengerfristig", 80, "Kreuzbandverletzung."),
            "Nsoki": ("rotation", 65, "Verletzt, fehlt zum Auftakt."),
        },
    },
    "FC Schalke 04": {
        "startelf": ["Karius", "Becker", "Katic", "Kurucay", "Ljubicic",
                     "Schallenberg", "Tanaka", "El-Faouzi", "Gosens", "Karaman", "Dina Ebimbe"],
        "bank": ["Aouchiche"],
        "sonder": {
            "Karaman": ("gesetzt", 65, "In der Startelf, als angeschlagen geführt."),
            "Kurucay": ("gesetzt", 75, "Steht in der Innenverteidigung der prognostizierten Startelf."),
            "Heekeren": ("verletzt_laengerfristig", 80, "Langfristige Knieverletzung."),
        },
    },
    "SV Elversberg": {
        "startelf": ["Kristof", "Gyamerah", "Pinckert", "Le Joncour", "Rohr",
                     "Günther", "Keidel", "Onyeka", "Darvich", "Poreba", "Petkov"],
        "bank": [],
        "sonder": {
            "Keidel": ("gesetzt", 75, "Steht im prognostizierten Mittelfeld der Startelf."),
            "Onyeka": ("gesetzt", 70, "Steht in der prognostizierten Startelf."),
        },
    },
    "SC Paderborn 07": {
        "startelf": ["Noll", "ter Horst", "Hoffmeier", "Scheller", "Sticker",
                     "Hansen", "Curda", "Ulrich", "Castaneda", "Obermair", "Millgramm"],
        "bank": ["Marino", "Pieringer", "Vidovic", "Batista Meier"],
        "sonder": {
            "Hoffmeier": ("gesetzt", 75, "Steht in der prognostizierten Innenverteidigung."),
            "Millgramm": ("gesetzt", 65, "Steht in der prognostizierten Startelf."),
        },
    },
}


def normalisiere(text: str) -> str:
    """Umlaute und Akzente auf ASCII, kleingeschrieben -- die Namen aus der
    LigaInsider-Prognose und aus kicker.player unterscheiden sich regelmäßig
    in der Schreibweise (Poręba/Poreba, Stanišić/Stanisic)."""
    zerlegt = unicodedata.normalize("NFKD", text.lower())
    ohne = "".join(c for c in zerlegt if not unicodedata.combining(c))
    for alt, neu in (("ß", "ss"), ("ø", "o"), ("đ", "d"), ("ł", "l")):
        ohne = ohne.replace(alt, neu)
    return " ".join(ohne.replace("-", " ").split())


def finde(kandidaten: list[dict], name: str) -> list[dict]:
    """Sucht den Spieler eines Vereins über den Nachnamen-Teilstring. Gibt
    ALLE Treffer zurück, damit der Aufrufer Mehrdeutigkeiten sieht statt
    stillschweigend den ersten zu nehmen (der Fall 'Jeff Chabot ist
    tatsächlich Julian Chabot' aus dieser Session)."""
    n = normalisiere(name)
    exakt = [k for k in kandidaten if normalisiere(k["name"]).split()[-1] == n]
    if exakt:
        return exakt
    teil = [k for k in kandidaten if n in normalisiere(k["name"])]
    return teil


def main() -> None:
    conn = db.get_connection()
    now = datetime.now(timezone.utc).isoformat()
    pool = [dict(r) for r in conn.execute(
        "SELECT player_id, name, team_name, position, market_value FROM kader_kandidat "
        "WHERE season_id = 'se-k00012026'"
    )]

    geschrieben, offen, mehrdeutig = 0, [], []
    for verein, plan in PROGNOSEN.items():
        kandidaten = [p for p in pool if p["team_name"] == verein]
        if not kandidaten:
            offen.append(f"Verein ohne Kandidaten in kader_kandidat: {verein}")
            continue

        # Startelf -> gesetzt, benannte Alternativen -> aufwaerts, Sonderlagen
        # überschreiben beides.
        einstufung: dict[str, tuple[str, int, str]] = {}
        for name in plan["startelf"]:
            einstufung[name] = ("gesetzt", 80, "Steht in der LigaInsider-Startelfprognose zum 1. Spieltag.")
        for name in plan.get("bank", []):
            einstufung[name] = ("aufwaerts", 55, "Von LigaInsider als Alternative/Bankoption zum 1. Spieltag geführt.")
        einstufung.update(plan.get("sonder", {}))

        for name, (wert, konf, notiz) in einstufung.items():
            if wert not in QUALITATIV_DELTA:
                raise ValueError(f"Unbekannter wert '{wert}' für {name}")
            treffer = finde(kandidaten, name)
            if not treffer:
                offen.append(f"{verein}: '{name}' nicht in kader_kandidat gefunden")
                continue
            if len(treffer) > 1:
                mehrdeutig.append(f"{verein}: '{name}' -> " + ", ".join(
                    f"{t['name']} ({t['position']}, {t['market_value']/1e6:.1f} Mio.)" for t in treffer))
                continue
            pid = treffer[0]["player_id"]
            conn.execute(
                "UPDATE annotation SET gueltig_bis = ? WHERE entity_typ = 'player' "
                "AND entity_id = ? AND schluessel = 'talent' AND gueltig_bis IS NULL",
                (HEUTE, pid),
            )
            conn.execute(
                "INSERT INTO annotation (entity_typ, entity_id, schluessel, wert, konfidenz, "
                "gueltig_ab, quelle, notiz, erfasst_am) VALUES ('player', ?, 'talent', ?, ?, ?, ?, ?, ?)",
                (pid, wert, konf, HEUTE, QUELLE, notiz, now),
            )
            geschrieben += 1

    conn.commit()
    print(f"{geschrieben} Talent-Annotationen aus den LigaInsider-Startelfprognosen geschrieben.")
    if mehrdeutig:
        print(f"\n{len(mehrdeutig)} mehrdeutige Namen (NICHT geschrieben, brauchen Handzuordnung):")
        for m in mehrdeutig:
            print("  " + m)
    if offen:
        print(f"\n{len(offen)} nicht zugeordnet:")
        for o in offen:
            print("  " + o)
    conn.close()


if __name__ == "__main__":
    main()
