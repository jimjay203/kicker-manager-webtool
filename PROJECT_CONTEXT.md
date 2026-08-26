# kicker-Managerspiel Interactive — Umsetzungsauftrag

Werkzeug zur datengetriebenen Kaderplanung für das kicker-Managerspiel Interactive. Lokal, keine Cloud, keine fremden Nutzerdaten.

**Harte Terminlage:** Die Bundesliga startet am **28. August 2026**. In der Bundesliga entfällt 2026/27 das September-Transferfenster, es gibt nur das Wintertransferfenster. Der zum Saisonstart gewählte Kader steht damit rund 17 Spieltage unveränderbar.

---

## 0. Umsetzungsstand

Damit keine bereits erledigte Arbeit für offen gehalten oder doppelt gemacht wird — dieser Abschnitt ist der einzige Teil des Dokuments, der sich mit jeder Sitzung ändert, der Rest ist Regelwerk/Architektur und bleibt stabil.

| Stufe | Inhalt | Stand |
|---|---|---|
| 0 | Regel-Audit | **erledigt**, siehe 10 — inkl. eines Fundes, den kein Rulebook zeigt: historische Regeländerungen bei Startelf-/Assist-Bonus (siehe 3.3-Fußnote) |
| 1 | Kennzahlen-Views + Preisresiduen | **erledigt.** Sieben SQL-Views (`src/kmgr/db/views.sql`) plus eine `TEMP VIEW v_kaufliste`, die die Modell-Jobs (`planner.model_price_prediction`/`model_points_prediction`) mit den Views verbindet. Preisresiduen- und Punkteprognose-Jobs schreiben jetzt sowohl CSV (`exports/`) als auch `planner.db` |
| 2 | Oberfläche: Spielertabelle + Kader-Editor | **FastAPI+React gebaut und end-to-end getestet.** 7 Seiten aus `design/PAGES.md` (Spieler, Kaderbau, Spieltag, Meldungen, Vereine, Neulinge, Datenstand), Backend `src/kmgr/api/` (Router je Seite, liest über `kmgr.db.connect`), Frontend `frontend/` (Vite+React+TS, Console-UI-Klassen, Chart.js). Produktivbetrieb verifiziert: `npm run build` + FastAPI liefert `frontend/dist` über `StaticFiles`+SPA-Fallback aus, alle Endpunkte gegen echte Daten getestet. Streamlit-Prototyp (`webapp/`) bleibt als Referenz liegen, nicht mehr weiterentwickelt |
| 3 | LigaInsider-Pipeline, Annotationen | **erledigt**, alle vier Stufen (5.1) implementiert und gegen die echte Seite getestet: `kmgr.ligainsider.scraper` (Sammeln), `.extract` (Extrahieren + Vorschlagen, BeautifulSoup, Struktur verifiziert), `.confirm` (Bestätigen, Namens-/Vereins-Vorschlag mit Konfidenz ≤ 0,8, Massenbestätigung ab wählbarer Schwelle). `planner.db`-Schema (`annotation`, `annotation_typ`, `meldung`, `xref_player`/`xref_team`, `termin`, `szenario`) steht. Über die API (Seite „Meldungen") jetzt auch bedienbar, nicht mehr nur CLI |
| 4 | Simulator, Optimierer, Szenarienvergleich | **erledigt.** Bootstrap-Simulator (`kmgr.optimizer.simulator`, zieht Punkte aus echten `player_match`-Zeilen des jeweiligen Spielers, wählt die beste Elf über die 7 zulässigen Formationen je simuliertem Spieltag) plus lokale Suche (`kmgr.optimizer.local_search`, Tauschzüge ab ILP-Startlösung, Zielgröße Median). CLI: `kmgr.optimizer.build_squad`. Szenario-Tabellen (`szenario`, `szenario_spieler`) jetzt **auch über die API genutzt** (Seite „Kaderbau": anlegen, Spieler hinzufügen/entfernen, Solver-Vorschlag mit Magenta-Markierung bis zur Annahme, Simulation mit Verteilungs-Histogramm) |
| 5 | Spieltags-Cockpit | Backend-Route (`/api/spieltag`) und Frontend-Seite existieren, zeigen vor dem 28.08.2026 den vorgesehenen Leer-Zustand. Eigentliche Aufstellungslogik noch nicht gebaut (erst ab Saisonstart sinnvoll testbar) |

**understat:** liegt für **6 Saisons** vor (2020/21–2025/26, lokal unter `data/understat/`), nicht nur 2025/26 — Ingest und Verknüpfung sind gelaufen. `xref_team`: 25 Vereine, Konfidenz 1.0. `xref_player`: 1.098 Spieler, Konfidenz ≥ 0,8.

**Aufsteiger-Team-IDs:** verifiziert. `tm-k00000002` = FC Schalke 04, `tm-k00000109` = SC Paderborn 07, `tm-k00000118` = SV Elversberg. Für die understat-Verknüpfung folgt daraus aber eine echte Grenze, kein Bug: Paderborn und Elversberg waren in keiner der 6 vorliegenden understat-Saisons (2020–2025) in der 1. Liga, folglich existiert für sie keine understat-Historie zum Matchen — nur Schalke ist über `xref_team` verknüpft (Konfidenz 1.0). Beide bekommen erst dann understat-Daten, wenn die laufende Saison 2026/27 dort erscheint.

**Kaderlücke der Aufsteiger vollständig behoben.** Alle drei Aufsteiger standen in `se-k00012026` ohne jede Vorsaisonleistung (Ursache siehe Abschnitt 2, „Registrierungs-Momentaufnahme"-Falle). `kmgr.ingest.derive_player_season` hat die fehlenden Zeilen aus `player_match` rekonstruiert (3.470 Zeilen über alle 21 Saisons, davon 256 in Liga 2/2025). `v_kaufliste` findet die Vorsaison jetzt liga-unabhängig über die neue View `v_vorsaison` (`views.sql`) — Startelf-Quote, Ausfallgründe und xG-Differenz eines Aufsteigers kommen jetzt aus seiner tatsächlichen Vorsaison, nicht mehr aus dem leeren Liga-1-Spiegel. `price_residuals`/`points_forecast` neu gerechnet, siehe 9.1/9.2 für die Zahlen — `hat_vorsaison` liegt jetzt bei 89/94 statt 17/95. `kmgr.validate` Prüfung 6 bestätigt weiterhin 0 verbleibende Lücken.

**Web-Oberfläche bewusst auf Liga 1 (Bundesliga) eingeschränkt.** Spieler-, Kaderbau- und Vereine-Seite haben keine Liga-Chips mehr, alles fest auf Liga 1 — nur die Bundesliga wird tatsächlich gespielt. Die Ingest-/Analyse-/Optimierer-CLI (`kmgr.ingest.*`, `kmgr.analysis.*`, `kmgr.optimizer.*`) bleiben ligenübergreifend nutzbar: Liga-2/3-Daten sind weiterhin die Trainingsgrundlage der Übergangs-Modelle (siehe 9.2, „Neulinge"-Seite unten) und werden nicht aus der Datenbank entfernt, nur nicht mehr in der Oberfläche angeboten.

**Neue Seite „Neulinge"** (`design/PAGES.md`): beantwortet, wie gut Aufsteiger-Spieler und Neuzugänge in der Bundesliga performen — nach Position, nach Zielverein, mit Marktwert als Indikator geprüft. Grundlage sind zwei neue Views (`v_punkte_normiert`, `v_uebergaenge` in `views.sql`), die reale Saisonübergänge 2020–2025 liga-unabhängig aufbereiten (dieselbe Regel-Normierung wie 9.1/9.2). Backend `src/kmgr/api/routers/neulinge.py`, Frontend `frontend/src/pages/NeulingePage.tsx`.

**Repo-Struktur:** von losen Skripten auf ein installierbares Package (`src/kmgr/`, `pip install -e .`) umgestellt, Daten (`data/`) und generierte Exporte (`exports/`) vom Code getrennt, alle Pfade über `kmgr.config` (Umgebungsvariablen `KMGR_*`) auflösbar. `frontend/` (Vite+React+TS) kam in diesem Durchlauf dazu. Docker-fertig: `Dockerfile` (Zwei-Stufen-Build, Node-Stage für `frontend/dist`, Python-Stage für Backend+Auslieferung) + `docker-compose.yml` (Port 8000, Web-Dienst als Default, Batch-Kommandos per `run --rm`). **Docker-Build selbst konnte in dieser Umgebung nicht ausgeführt werden** (Daemon nicht verfügbar) — stattdessen die exakten Dockerfile-Schritte einzeln nachvollzogen: `pip install -r requirements.txt && pip install -e .` in einer isolierten venv, `npm ci && npm run build` fürs Frontend, und `uvicorn kmgr.api.main:app` gegen den gebauten `frontend/dist` laufen lassen — alle Endpunkte und der ausgelieferte SPA-Fallback funktionierten. Ein echter `docker build` steht dennoch aus und sollte vor Produktivnutzung einmal laufen.

Node.js war in der Entwicklungsumgebung nicht vorinstalliert und wurde per Homebrew nachinstalliert (`brew install node`, v26).

Ergebnisse bereits vorliegender Modelle: siehe 9.1/9.2 (jeweils Unterabschnitt „Bereits vorliegende Ergebnisse“) und 9.4 (Simulator-Ergebnis).

---

## 1. Auftrag und Prioritäten

Daraus die Reihenfolge:

| Stufe | Inhalt | Bis wann |
|---|---|---|
| 0 | Regel-Audit (Abschnitt 10) | sofort, blockiert alles |
| 1 | Kennzahlen-Views + Preisresiduen | vor dem 28.8. |
| 2 | Oberfläche: Spielertabelle + Kader-Editor | vor dem 28.8. |
| 3 | LigaInsider-Pipeline, Annotationen | laufende Saison |
| 4 | Simulator, Optimierer, Szenarienvergleich | laufende Saison |
| 5 | Spieltags-Cockpit | vor dem ersten Spieltag, wenn es zeitlich geht |

Stufe 5 ist langfristig der größte Hebel (siehe 3.6), aber Stufe 1 und 2 entscheiden über den Kader, der die halbe Saison hält.

## 2. Bestand

Die Ingest-Pipeline läuft und die kicker-Daten liegen vollständig in SQLite vor: Saisons ab 2020, Ligen 1 bis 3. Tabellen `raw_payload`, `season`, `team`, `player`, `player_season`, `match`, `player_match`.

Zwei Granularitäten: `player_season` (Saisonsummen inklusive Marktwert, Position, Verein, Geburtsdatum) und `player_match` (pro Spieler und Spiel: Punkte, Note, Status `STARTER`/`BENCH`/`INACTIVE`, Teilpunkte, `missed_info`).

**Verifizierte Falle: die kicker-Saisondatei ist eine Registrierungs-Momentaufnahme, keine historische Kaderliste.** Sie listet einen Spieler nur unter dem Verein und in der Liga, in der er *aktuell* geführt wird. Wechselt ein ganzer Verein die Liga (Auf-/Abstieg), verschwindet sein kompletter Kader aus der Datei der alten Saison — obwohl `player_match` seine Einsätze und Punkte für diese Saison vollständig enthält. Das Muster ist über alle 21 Saisons exakt: jedes Team mit auffällig wenigen `player_season`-Zeilen ist ein Team mit Ligawechsel zur Folgesaison (Beispiel Liga 2/2025: Elversberg 0, Schalke 2, Paderborn 2 — alle drei 2026 aufgestiegen; Düsseldorf 2, Münster 1 — beide 2026 abgestiegen). Betraf 72–392 Spieler je Saison, rund 3.400 Zeilen insgesamt. `kmgr.ingest.derive_player_season` rekonstruiert diese Zeilen aus `player_match`/`match` (Verein über die Häufigkeit in `(home_team_id, guest_team_id)` je Spiel — der eigene Verein steckt in jedem Spielpaar, der Gegner wechselt; Kennzahlen exakt wie kicker selbst aggregiert, gegen alle vorhandenen Payload-Zeilen reproduktionsgeprüft, siehe `tests/test_derive_player_season.py`). Abgeleitete Zeilen tragen `herkunft='abgeleitet'` (sonst `'payload'`) und lassen `position`/`market_value`/`shirt_number`/`height`/`weight` `NULL`, weil diese aus Spieltagsdaten nicht ableitbar sind. Payload-Zeilen werden nie überschrieben. `kmgr.validate` Prüfung 6 (`check_roster_gaps`) hält den Zustand fest: 0 Vereine/Spieler ohne Kaderzeile nach einem vollständigen Lauf, sonst ist eine neue Saison importiert und die Ableitung noch nicht nachgezogen.

**Zweite, davon unabhängige Falle: `player_season`-Zeilen der noch nicht begonnenen Saison spiegeln die Vorsaison.** Bevor die erste Spieltagsdatei einer Saison geladen ist, liefert die kicker-Saisondatei für `rating_*`/`starter`/`goals`/etc. exakt die Werte der Vorsaison (Beispiel: Kane in `se-k00012026` mit 407 Punkten/25 Startelf/36 Toren, identisch mit seiner 2025er Zeile, obwohl Liga 1 2026 zum Ingest-Zeitpunkt 0 `player_match`-Zeilen hatte). Für abgeschlossene Saisons stimmen diese Felder dagegen exakt mit `SUM(player_match.points)` etc. überein (geprüft: 2 Abweichungen bei 2.876 Liga-1-Zeilen 2020–2025) — es gibt also keinen systematischen Versatz, nur die jeweils laufende/kommende Saison ist ein Spiegel. Und dieser Spiegel wird nur aus der 1. Liga gefüllt: Aufsteiger stehen dort mit 0. Folge (vor der Ableitungs-Ergänzung oben): 78 von 95 Aufsteiger-Spielern hatten in `planner.model_points_prediction` `hat_vorsaison=0`. Betrifft ausschließlich Views/Modelle, die die Vorsaison *derselben Liga* suchen (`v_kaufliste`, `v_einsatzsicherheit` in `views.sql`) — noch nicht nachgezogen, siehe Stufe 1 unten.

**understat liegt für 6 Saisons vor** (2020/21–2025/26, nur 1. Bundesliga, lokal unter `understat/`): `teams` (18 Vereine je Saison, `history[]` mit einer Zeile pro Spiel: xG, xGA, npxG, ppda, deep, xpts), `players` (481–511 Saison-Aggregate je Saison mit Minuten, xG, xA, Schüssen, Key Passes, xGChain, xGBuildup — alle Felder als String, beim Ingest gecastet), `dates` (306 Ansetzungen je Saison mit Ergebnis, xG, Prognose). Team- und Spieler-IDs sind über alle Saisons stabil.

**understat Spieler-pro-Spiel + Schüsse jetzt zusätzlich ingested** (`understat_ingest.py`): die o.g. Saison-Aggregate lagen bereits als `understat_*`-Tabellen in `kicker.db`, aber ohne die Spielebene darunter. `understat/json/<match_id>.json` (1.836 Files, ein File je Spiel 2020–2025, jeweils `rosters` + `shots`) liegt jetzt vollständig in einer eigenen dritten Datei `data/understat.db` (`schema_understat.sql`: `understat_player_match` 56.718 Zeilen, `understat_shot` 47.928 Zeilen) — bewusst nicht in `kicker.db` (read-only für dieses Webtool) und nicht in `planner.db` (Handeingaben), sondern eine dritte Datei, von `db.py` wie `kicker.db` nur lesend angehängt. Gegen `kicker.understat_player_season` validiert: 2.987 Spieler-Saisons geprüft, 0 Abweichungen bei Minuten/Toren/Assists/xG. Match-Verknüpfung understat↔kicker über `xref_team`+Saison ist 1.836/1.836 exakt (View `v_us_match_xref` in `views.sql`). Weitere TEMP-Views: `v_us_spieler_spiel` (Spielzeile mit kicker-`player_id`), `v_us_spiel_vs_kicker` (understat-xG **je Spiel** neben kicker-Punkten **desselben Spiels**, bisher nur auf Saisonebene möglich), `v_us_spieler_saison` (Startelf-/Joker-Aufteilung, xG/xA je 90 Minuten — im vorhandenen Saison-Aggregat nicht enthalten), `v_us_positionsarbitrage` (siehe 4.4) und `v_us_standards` (siehe 6, Elfmeter-/Freistoßschützen-Vorschlag).

**understat.db jetzt selbst-tragend** (`understat_mirror.py`): die o.g. Saison-Aggregate + die kicker-Verknüpfung (`understat_team`, `understat_player`, `understat_match`, `understat_player_season`, `understat_team_match`, `xref_player`, `xref_team`, zusammen ~11.000 Zeilen) sind aus `kicker.db` nach `data/understat.db` gespiegelt (verifiziert: alle sieben Tabellen exakt gleiche Zeilenzahl wie im Ursprung). Bewusst ein Spiegeln, kein Verschieben — drei Feldgruppen existieren ausschließlich in `kicker.db` und sind aus den lokalen Spiel-JSONs nicht rekonstruierbar (`understat_team_match.ppda_*/deep*/xpts` aus der Saison-„teams"-Payload, `understat_player_season.position`/`team_title` als Saison-Code, `understat_match.forecast_w/d/l`) — `kicker.db` bleibt also Ursprung und wird bei jedem Lauf neu gespiegelt. Alle `v_us_*`-Views sowie `v_einsatzsicherheit`/`v_xg_differenz`/`v_team_kennzahlen` lesen die understat↔kicker-Verknüpfung jetzt aus `understat.xref_player`/`understat.xref_team`, nicht mehr aus `kicker.xref_player`/`kicker.xref_team`.

## 3. Regelwerk 2026/27

Grundlage sind die offiziellen kicker-Spielregeln und FAQ, Stand August 2026.

### 3.1 Kader und Budget

- Exakt 22 Spieler: **3 Torhüter, 7 Abwehrspieler, 7 Mittelfeldspieler, 5 Stürmer**
- Budget **42,5 Mio. €** (Bundesliga), 10 Mio. € (2. Liga), 6 Mio. € (3. Liga)
- Kein Vereinslimit (seit 2021/22)
- Restbudget verfällt nicht, es bleibt bis zur nächsten Transferphase erhalten
- Marktwerte legt die Redaktion fest, sie ändern sich **innerhalb einer Saison nicht**
- Positionen werden vor Saisonstart einmalig festgelegt und gelten die ganze Saison, unabhängig vom realen Einsatz

### 3.2 Formationen

3-4-3, 3-5-2, 4-3-3, 4-4-2, 4-5-1, 5-3-2, 5-4-1.

Constraints für den Optimierer: 1 Torwart, 3–5 Abwehr, 3–5 Mittelfeld, 1–3 Sturm. Formation pro Spieltag frei wählbar und während des Spieltags änderbar.

### 3.3 Punktesystem

| Ereignis | Punkte |
|---|---|
| Startaufstellung | +4 |
| Einwechslung | +2 |
| Tor Torwart / Abwehr / Mittelfeld / Sturm | +6 / +5 / +4 / +3 |
| Assist | +2 |
| Spieler des Spiels | +3 |
| Weiße Weste (Torhüter, komplettes Spiel ohne Gegentor) | +2 |
| Gelb-Rote Karte / Rote Karte | −3 / −6 |

Noten: 1,0 → +10 bis 6,0 → −10, in Halbnotenstufen. Geschlossene Form: **(3,5 − Note) × 4**.

Eine Note gibt es in der Regel ab **25 Minuten in der regulären Spielzeit**, bei außergewöhnlicher Leistung auch früher.

> **Fußnote aus dem Regel-Audit (10), nicht aus einem Rulebook, sondern aus den echten `player_match`-Daten aller 21 Saisons gemessen:** Die obige Tabelle gilt exakt für **2024/25 und 2025/26** (und damit vermutlich 2026/27). Sie galt **nicht durchgehend**:
> - **Startelf-Bonus:** 2020/21 nur **+2**, ab 2021/22 die oben stehenden **+4**.
> - **Assist-Bonus:** 2020/21 bis 2023/24 nur **+1**, erst ab 2024/25 die oben stehenden **+2**.
>
> Beide Brüche sind saisonweise exakt (0 Ausreißer innerhalb einer Saison), ligenübergreifend synchron (Liga 1/2/3 gemeinsam). Torpunkte nach Position (5/4/3 für Abwehr/Mittelfeld/Sturm), Notenformel, Karten- und Weiße-Weste-Bonus sind dagegen über alle 21 Saisons konstant. Für jedes saisonübergreifende Modell (Preisfunktion, Punkteprognose) heißt das: Punktesummen aus Saisons vor 2021/22 bzw. 2024/25 nicht ungeprüft poolen, sondern auf das aktuelle Regelwerk hochrechnen (siehe 9.1/9.2) oder den Zeitraum einschränken. Der Torwart-Torbonus (+6) ist in den Beispieldaten nicht separat verifiziert (nur 16 beobachtete Torhüter-Tore über alle Saisons, zu wenig für eine belastbare Ratio-Prüfung) — als Vorgabe aus dem offiziellen Regelwerk übernommen, nicht selbst nachgerechnet.

### 3.4 Spieltagsmechanik

- Gewertet wird **nur die Startelf**, es gibt **keine automatischen Nachrücker**
- Seit 2021/22 ist der Kader nicht mit dem ersten Anpfiff gesperrt: Spieler, deren Spiel noch nicht begonnen hat, können gegen Spieler getauscht werden, die noch nicht im Einsatz waren — inklusive Formationswechsel, theoretisch bis zum letzten Spiel des Spieltags
- Auswertung montagvormittags, bei englischen Wochen donnerstags

### 3.5 Transfers

**Bundesliga 2026/27: nur das Wintertransferfenster**, maximal vier Transfers. Das Deadline-Day-Fenster entfällt wegen des späten Saisonstarts. Liga 2 und 3 behalten beide Fenster.

Transfers nur positionsgleich. Fenster montags 12 Uhr bis freitags zum Anstoß. Wer den gekauften Spieler im Winter wieder abgibt und den ursprünglichen zurückholt, stellt sein Kontingent zurück.

### 3.6 Sonderfälle mit strategischem Wert

- **Nachholspiele:** Es gilt die Aufstellung des ursprünglichen Spieltags. Spieler abgesagter Partien werden bis zur Auswertung nicht gesperrt. Die Regeln nennen ausdrücklich, dass man verletzte oder gesperrte Spieler bewusst aufstellen kann, weil sie im Nachholspiel noch punkten.
- **Nachwertungen:** Assists können nachträglich umgeschrieben, Platzverweise nachträglich erfasst werden. Punkte vergangener Spieltage ändern sich dadurch.
- **Ligaabgänge:** Ein Spieler, der den Wettbewerb verlässt, bleibt im Kader, kann aber nicht mehr punkten.
- Kader anderer User sind erst ab dem 1. Spieltag sichtbar.

### 3.7 Wie Marktwerte und Positionen entstehen

Die Redaktion berücksichtigt laut FAQ **Vorjahresleistung und individuelles Potenzial**. Positionen legt die Datenredaktion vor Saisonstart mit den Vereinsreportern nach der größten Wahrscheinlichkeit fest.

## 4. Strategische Konsequenzen

**4.1 Preisresiduen messen eine Meinung.** Weil der Preis auch die Potenzialeinschätzung enthält, ist die Abweichung von einer rein leistungsbasierten Preisfunktion die Prognose der Redaktion, kein Rechenfehler. Residuen sind Kandidaten, keine Kaufsignale — am wertvollsten dort, wo eine objektive Größe (xG, Minuten, Einsatzquote) der Einschätzung widerspricht.

**4.2 Robustheit vor Erwartungswert.** Ohne Reparaturfenster muss der Kader 17 Spieltage überstehen. Zielgröße ist nicht der Mittelwert, sondern Median und unteres Quantil der Saisonsumme. Abgangsrisiko gehört ins Modell, nicht nur Verletzungsrisiko.

**4.3 Bankplätze sind Optionswert.** Ohne automatische Nachrücker realisiert sich der Wert nur bei eigener Aktion. Bewertung nicht nach Punkteerwartung, sondern nach Nutzen im Ausfallszenario: möglichst billig bei ausreichender Einsatzwahrscheinlichkeit. Bester Spezialfall ist der Ersatztorwart desselben Vereins — er spielt genau dann, wenn der eigene Stammkeeper nicht spielt. **Bereits in `kader_optimizer_v2.py` umgesetzt** (Torwart-Trio aus einem Verein, siehe 9.1 „Bereits vorliegende Ergebnisse“) — aber noch nicht mit dem Simulator aus 9.4 bewertet, nur intuitiv begründet.

**4.4 Positionsarbitrage.** Die Position ist eine feste Vorabzuordnung. Ein als Mittelfeldspieler geführter Spieler, der faktisch stürmt, bringt 4 statt 3 Punkte pro Tor und belegt einen der 7 Mittelfeld- statt einen der 5 Sturmplätze. Understats Mehrfach-Positionscodes (`F M S`, `D M S`) identifizieren diese Fälle. Systematisch auswertbar, dem Bauchgefühl nicht zugänglich. **Jetzt als Kennzahl vorhanden**: `v_us_positionsarbitrage` (`views.sql`) zählt je Spieler-Saison die tatsächlichen Spielpositionen (aus `understat_player_match`, granularer als der Saison-Mehrfachcode: `DC`/`DMC`/`DL`/`DR` → Abwehr, `MC`/`AMC`/`AMR`/`AML`/`ML`/`MR` → Mittelfeld, `FW`/`FWL`/`FWR` → Sturm, `GK` → Torwart, `Sub`-Zeilen ohne Positionsangabe zählen nirgends mit) gegen die feste kicker-Position (`player_season.position`, saisongenau). Noch nicht in ein UI oder einen Score übersetzt, siehe 13.

**4.5 Einsatzsicherheit dominiert.** Einsätze allein ergeben bei einem Dauerspieler rund 136 Punkte pro Saison, bevor er irgendetwas leistet (bei aktuellem Regelwerk — vor 2021/22 waren es wegen des niedrigeren Startelf-Bonus nur rund 68, siehe 3.3-Fußnote).

**4.6 Der Live-Hebel.** Weil bis zum jeweiligen Anpfiff umgestellt werden darf, ist die Reaktion auf veröffentlichte Aufstellungen der größte Einzelhebel — größer als jede xG-Verfeinerung.

## 5. Datenquellen

| Quelle | Status | Nutzung |
|---|---|---|
| kicker Saison-/Spieltagsdateien | Hauptquelle | vorhanden, Ingest läuft |
| kicker CSV-Export im Transfermarkt | erlaubt | aktuelle Marktwerte bequem holen |
| understat | frei nutzbar | xG, Minuten; nur 1. Liga, 6 Saisons vorhanden |
| LigaInsider | technisch offen, Plus-Abo fair | Verletzungen, Sperren, Startelf-Prognosen |
| Wikidata (SPARQL) | CC0 | Vertragsenden, falls gebraucht |
| OpenLigaDB | offen, crowdsourced | allenfalls Pokaltermine, nie als Wahrheitsquelle |
| Transfermarkt | **per robots.txt untersagt** | nicht anbinden, Handeingabe bei Bedarf |
| Sofascore | **per Nutzungsbedingungen untersagt** | nicht anbinden |
| UEFA-Website | clientseitig gerendert, keine öffentliche API | nicht anbinden, siehe 5.2 |

**Grundregeln für jede Anbindung:** robots.txt respektieren, Abrufe sparsam und mit ETag/Last-Modified, realistischer User-Agent, Rohdaten mit Abrufzeitpunkt archivieren, Artikeltexte nicht weiterverbreiten. Zugangs-Konfigurationen und Cache gehören nicht ins öffentliche Repo.

### 5.1 LigaInsider

Eine URL pro Liga liefert alle Vereine gruppiert, serverseitig gerendert, kein JavaScript nötig: `/bundesliga/verletzte-und-gesperrte-spieler/`.

> **In diesem Webtool-Repo:** die analogen Seiten für 2. und 3. Liga (`/2-bundesliga/…`, `/3-liga/…`) existieren bei LigaInsider nicht mehr (404) -- `ligainsider_scraper.py`/`ligainsider_extract.py` laufen deshalb nur noch gegen Liga 1.

**Entscheidend: Spieler- und Vereins-IDs stecken in den Links** (`/emre-can_1812/`, `/borussia-dortmund/14/`). Es wird also **nicht über Namen gematcht, sondern einmalig über IDs** — danach ist die Zuordnung zu `pl-k...` dauerhaft stabil, auch bei Vereinswechsel und Umlautschreibweisen.

**Der Status steckt im Icon-Dateinamen** (`verletzung.png`, `aufbautraining.png`, `gelb-rote-karte.png`, `verbannung.png`) — robuster auszulesen als der Anzeigetext. `aufbautraining` ist die wertvollste Kategorie, weil dort die Einsatzwahrscheinlichkeit unsicher und damit informativ ist.

Die Diagnosetexte („Kreuzbandriss", „Muskelverletzung Oberschenkel", „Trainingsrückstand", „Nicht berücksichtigt") decken sich weitgehend mit kickers `missed_info` — dadurch lassen sie sich direkt gegen die historische Startelf-Realität kalibrieren. (`kaufliste_2026.py` klassifiziert `missed_info` bereits per Keyword in Verletzung/Sperre/sonstige — Grundlage für die Kalibrierung, siehe unten.)

Schwäche: „Fehlt seit" ist relativ angegeben („3 Monaten und 3 Tagen"). Lösung: beim ersten Auftauchen einer Zeile das Beobachtungsdatum selbst festhalten; die Ungenauigkeit betrifft dann nur den Altbestand.

**Pipeline in vier getrennten Stufen:** Sammeln (Rohpayload mit Abrufzeitpunkt) → Extrahieren (Kandidaten) → Vorschlagen (Prüfliste) → Bestätigen (erst dann nach `annotation`). **Weder Scraper noch Sprachmodell schreiben je direkt in die Faktentabelle.** Bei einigen Dutzend Meldungen pro Woche ist die Bestätigung Minutenarbeit.

**Veröffentlichungsdatum speichern, nie überschreiben.** Jede Meldung ist ein Ereignis mit Zeitstempel, kein Zustand. Nur so lässt sich rekonstruieren, was man an einem bestimmten Samstag um 14:00 Uhr hätte wissen können — sonst ist jeder Rücktest des Cockpits wertlos, weil er mit Zukunftswissen rechnet.

**Statusvokabular kalibrieren:** Aus `player_match` ist für jeden vergangenen Spieltag bekannt, ob der Spieler tatsächlich in der Startelf stand. Damit wird aus jedem Statuswort eine messbare Einsatzwahrscheinlichkeit. Etwa acht Stufen, gegen die Historie kalibriert; speist direkt die Verfügbarkeitsziehung im Simulator.

> **Umsetzungsstand:** Sammeln/Extrahieren/Vorschlagen/Bestätigen sind implementiert (`kmgr.ligainsider.scraper`/`.extract`/`.confirm`) und gegen die echte Seite getestet — Struktur wie oben beschrieben bestätigt (Spieler-/Vereins-IDs in Links, Status im Icon-Dateinamen, `<h2>`-Gruppierung je Verein). Ein Testlauf gegen Liga 1 lieferte 50 Zeilen, davon 45 automatisch mit Konfidenz 0,8 einem `pl-k...` zuordenbar (Namens-/Vereinsabgleich, keine ID-Übereinstimmung wie bei understat möglich — LigaInsider hat keine mit kicker gemeinsame ID). Die **Statusvokabular-Kalibrierung gegen die Historie ist noch nicht gebaut** (nur die vier LigaInsider-Icon-Kategorien werden roh übernommen, keine Acht-Stufen-Einsatzwahrscheinlichkeit) — Nacharbeit, siehe 13.

**Zweite LigaInsider-Quelle: Ranking-Tabellen.** Zusätzlich zur Verletzten-/
Gesperrten-Seite bietet LigaInsider 22 saisonale Ranking-Kategorien
(`/bundesliga/ranking-top-10/<kategorie>/saison-<jahr>-<jahr+1>/`) —
Passquote, Zweikampf-/Luftkampf-/Tacklingquote, Fouls, geklärte/abgefangene
Bälle, Balleroberungen/-verluste, erfolgreiche Dribblings,
Torschussvorlagen, kreierte Großchancen, Torschüsse, Schussgenauigkeit,
Fehler vor Schuss/Gegentor, geblockte Bälle, abgewehrte Schüsse, Paraden,
Weiße Weste, Strafraumbeherrschung, abgewehrte Elfmeter, vereitelte
Großchancen. Trotz „top-10" im URL-Pfad enthält jede Tabelle **alle**
Spieler der Liga mit mindestens einer Aktion (verifiziert: Tacklingquote
2024/25 = 243 Zeilen). Die Spieler-Link-ID ist dieselbe numerische
LigaInsider-ID wie auf der Verletzten-Seite — ein einmal über die
Verletzten-Pipeline bestätigter Spieler (`xref_player`, `quelle='ligainsider'`)
matcht sein Ranking automatisch über dieselbe ID, **kein eigener
Vorschlagen/Bestätigen-Schritt nötig**.

> **Umsetzungsstand:** `ligainsider_ranking_scraper.py`/`_ingest.py`
> implementiert und gegen die echte Seite getestet. Rohpayload
> (`kind='ligainsider_ranking'`) und strukturierte Daten (Tabelle `ranking`,
> eine Zeile je Metrik-Spalte — die Kategorien haben 1–3 kategoriespezifische
> Metrik-Spalten neben dem gemeinsamen Kern Rang/Verein/Position/Einsätze/
> Spielminuten, deshalb EAV statt fixer Spaltenliste je Kategorie) liegen in
> der neuen `data/ligainsider.db` (siehe Abschnitt 6). Abgerufen: Liga 1,
> alle 22 Kategorien, Saisons 2020/21–2026/27 (2026/27 vor Saisonstart mit 0
> Zeilen, sauber behandelt). Kein Vorschlagen/Bestätigen-Workflow für
> Ranking-Spieler ohne bestehendes `xref_player`-Match — bleiben roh über die
> LigaInsider-ID auswertbar, aber ohne `pl-k...`-Zuordnung; ausbaubar bei
> Bedarf. Kein UI in diesem Durchlauf.

### 5.2 Europapokal ohne Anbindung

Die UEFA-Seite ist clientseitig gerendert und liefert bei einfachem Abruf keine Spiele. Wichtiger: **Die Auslosung der CL-Ligaphase ist am 27. August 2026, einen Tag vor dem Bundesligastart** — zum Zeitpunkt der Kaderentscheidung existieren die Ansetzungen noch nicht.

Für das Rotationsmodell genügen zwei Handeingaben:

1. Welche Bundesligisten europäisch spielen (vier in der CL, dazu EL- und Conference-League-Starter) — als Annotation `europapokal` je Verein.
2. Die Rahmentermine als kleine Kalendertabelle: CL-Ligaphase 8. September 2026 bis 27. Januar 2027, K.o.-Playoffs ab 16. Februar 2027, Achtelfinale 9./10. und 16./17. März, Viertelfinale 6./7. und 13./14. April, Halbfinale 27./28. April und 4./5. Mai, Finale 5. Juni 2027. Conference League ab Mitte Oktober. Termine können sich ändern.

Ab Spieltag 1 ist die Rotationslage ohnehin beobachtbar statt prognostizierbar.

## 6. Datenmodell-Erweiterungen

Alles Neue kommt in eine **eigene Datei `planner.db`**, die per `ATTACH` neben die kicker-Datenbank gezogen wird. Damit lässt sich die kicker-Datenbank jederzeit wegwerfen und neu aufbauen, ohne Handarbeit zu verlieren.

**Zwei unverhandelbare Regeln:** Handeingaben landen nie in den Ingest-Tabellen, und der Ingest überschreibt sie nie.

> **Umsetzungsstand:** `planner.db` mit dem Schema unten ist angelegt (`src/kmgr/db/schema_planner.sql`, per `kmgr.db.connect.connect()` als Schema `planner` an `kicker.db` angehängt). Zwei Ergänzungen gegenüber der ursprünglichen Planung: `annotation_typ` ist mit den unten aufgeführten Standard-Schlüsseln vorbefüllt (`kapitaen`, `elfmeter`, `talent`, `europapokal`, `vertrag_bis`, plus `ligainsider_status` für die LigaInsider-Pipeline); `xref_player`/`xref_team` hier sind **nur für neue Quellen ab jetzt** (aktuell LigaInsider) — die bereits fertige understat-Verknüpfung bleibt als eigene, einfachere Tabelle direkt in `kicker.db` (siehe 7), nicht migriert, um sie nicht zu riskieren. Zusätzlich zwei nicht ursprünglich geplante Tabellen `simulation_lauf`/`simulation_ergebnis` für den Simulator (9.4).
>
> Der Streamlit-Prototyp (`webapp/talents.py`) legt weiterhin eine einfache `talent_pick`-Tabelle **direkt in `kicker.db`** an — bewusst nicht angefasst, da die Weboberfläche nicht Teil dieses Durchlaufs ist (11). Migration auf `annotation` (Schlüssel `talent`) folgt mit dem FastAPI-Rewrite.
>
> **Wichtige Falle beim Bauen gefunden:** Eine dauerhafte View, die von einer Datenbank in die andere zeigt, macht die Zieldatenbank für jeden künftigen eigenständigen Zugriff unbenutzbar (`malformed database schema`, SQLite prüft beim Öffnen alle gespeicherten Objekte) — real passiert, `planner.db` musste deswegen einmal neu gebaut werden. Lösung: `v_kaufliste` (unten, verbindet `planner.model_price_prediction` mit den kicker-seitigen Views) ist eine `TEMP VIEW`, die nur pro Verbindung existiert, nie auf Platte. SQLite erlaubt persistente views nur in die angehängte Datenbank, die auf die Hauptdatenbank zeigt, nie umgekehrt — auch das beim Testen verifiziert, nicht angenommen.
>
> **In diesem Webtool-Repo (kicker-manager-webtool) seitdem weiter aufgeteilt:** `raw_payload`/`meldung`/`xref_player`/`xref_team` unten liegen hier **nicht** in `planner.db`, sondern in einer vierten, eigenen Datei `data/ligainsider.db` (`schema_ligainsider.sql`) — schreibbar angehängt, weil der Webprozess selbst hineinschreibt (anders als kicker.db/understat.db). `planner.db` in diesem Repo enthält dadurch wirklich nur noch `annotation`/`annotation_typ`/`szenario`/`szenario_spieler` plus die Modell-/Simulationstabellen unten. Grund: dieselbe Logik wie bei der understat-Verknüpfung (siehe direkt oben) — kicker.db/understat.db/ligainsider.db sollen je für sich wegwerfbar und neu aufbaubar bleiben, ohne dass eine Migration sie mit planner.db verklebt. Zusätzlich neu in `ligainsider.db`: `ranking` (22 LigaInsider-Ranking-Kategorien, siehe 5.1).

```sql
-- Handerfasste und abgeleitete Zusatzinformation
CREATE TABLE annotation (
  id          INTEGER PRIMARY KEY,
  entity_typ  TEXT NOT NULL,      -- 'player' | 'team'
  entity_id   TEXT NOT NULL,      -- pl-k... / tm-k...
  schluessel  TEXT NOT NULL,      -- 'elfmeter' | 'freistoss' | 'kapitaen' | 'talent' | 'europapokal' | 'vertrag_bis'
  wert        TEXT,
  konfidenz   INTEGER,            -- 0–100, NULL bei Fakten
  gueltig_ab  TEXT NOT NULL,
  gueltig_bis TEXT,               -- NULL = aktuell
  quelle      TEXT,
  notiz       TEXT,
  erfasst_am  TEXT NOT NULL
);

CREATE UNIQUE INDEX annotation_aktuell
  ON annotation (entity_typ, entity_id, schluessel)
  WHERE gueltig_bis IS NULL;

-- Erlaubte Schlüssel und Wertebereiche, damit nicht 'kapitaen', 'Kapitän'
-- und 'captain' nebeneinander entstehen
CREATE TABLE annotation_typ (
  schluessel  TEXT PRIMARY KEY,
  entity_typ  TEXT NOT NULL,
  wertebereich TEXT,              -- 'bool' | 'rang' | 'datum' | 'skala'
  ist_fakt    INTEGER NOT NULL,   -- 1 = überprüfbar, 0 = Einschätzung
  beschreibung TEXT
);

-- Zuordnung zu externen Quellen
CREATE TABLE xref_player (
  player_id   TEXT NOT NULL,
  quelle      TEXT NOT NULL,      -- 'understat' | 'ligainsider'
  externe_id  TEXT NOT NULL,
  methode     TEXT,               -- 'id' | 'name+verein' | 'manuell'
  konfidenz   INTEGER,
  PRIMARY KEY (player_id, quelle)
);

CREATE TABLE xref_team (
  team_id     TEXT NOT NULL,
  season_id   TEXT NOT NULL,
  quelle      TEXT NOT NULL,
  externe_id  TEXT NOT NULL,
  PRIMARY KEY (team_id, season_id, quelle)
);

-- Meldungen als Ereignisse, nie überschreiben
CREATE TABLE meldung (
  id             INTEGER PRIMARY KEY,
  quelle         TEXT NOT NULL,
  externe_id     TEXT,
  veroeffentlicht TEXT,           -- Zeitstempel der Quelle
  abgerufen_am   TEXT NOT NULL,
  player_extern  TEXT,
  team_extern    TEXT,
  status_code    TEXT,            -- aus dem Icon-Dateinamen
  grund          TEXT,
  rohtext        TEXT,
  verarbeitet    INTEGER NOT NULL DEFAULT 0,
  annotation_id  INTEGER          -- gesetzt nach Bestätigung
);

-- Termine außerhalb der Liga (Pokal, Europapokal)
CREATE TABLE termin (
  id          INTEGER PRIMARY KEY,
  team_id     TEXT,               -- NULL = betrifft alle Teilnehmer
  wettbewerb  TEXT NOT NULL,
  runde       TEXT,
  datum_von   TEXT NOT NULL,
  datum_bis   TEXT,
  quelle      TEXT
);

-- Benannte Kaderentwürfe
CREATE TABLE szenario (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  season_id   TEXT NOT NULL,
  notiz       TEXT,
  erstellt_am TEXT NOT NULL
);

CREATE TABLE szenario_spieler (
  szenario_id INTEGER NOT NULL REFERENCES szenario(id),
  player_id   TEXT NOT NULL,
  PRIMARY KEY (szenario_id, player_id)
);
```

Hinweis zu `xref_team`/`xref_player` oben: Das bereits laufende `link_understat.py` legt eine **eigene, einfachere** Version dieser beiden Tabellen direkt in `kicker.db` an (`xref_team(kicker_team_id, understat_team_id, method, confidence, derived_from_season)`, `xref_player(kicker_player_id, understat_player_id, method, confidence, note)` — Ergebnisse siehe Umsetzungsstand oben). Beim `planner.db`-Umzug entscheiden, ob die bestehenden Tabellen in das hier spezifizierte generische `(entity, quelle, externe_id)`-Schema migriert werden oder als kicker-seitige Spezialtabellen bestehen bleiben und `planner.db` nur LigaInsider bekommt.

**Historisierung statt Update:** Ändert sich ein Wert, wird die alte Zeile über `gueltig_bis` geschlossen und eine neue mit neuem `gueltig_ab` angelegt. Nur so lässt sich gegen jeden Spieltag korrekt joinen und im Rückblick sehen, wann etwa die Elfmeterhoheit gewechselt ist.

**Fakt gegen Einschätzung trennen:** Kapitän und Elfmeterschütze sind überprüfbare Fakten mit Gültigkeitszeitraum. „Talent mit Startelfpotenzial" ist eine datierte Prognose mit Konfidenz. Weil beides getrennt bleibt, lässt sich am Saisonende auswerten, wie gut die eigenen Einschätzungen waren — und ob die mit hoher Konfidenz besser lagen. Das ist die einzige Datenquelle im Projekt, die sonst niemand hat.

**Vorschläge statt Handarbeit, wo möglich:** Elfmeterschützen sind aus understat ableitbar — `goals` − `npg` ist die Elfmeterausbeute, auf Teamebene ergibt `xG` − `npxG` geteilt durch etwa 0,76 die Anzahl zugesprochener Elfmeter. Verschossene tauchen nicht auf, die Quote unterschätzt die Schützenrolle also leicht. Richtiger Ablauf: automatisch vorschlagen, manuell korrigieren. **Für Freistöße geht das doch**, seit der Schuss-Ebene aus `understat_ingest.py`: `v_us_standards` (`views.sql`) zählt je Spieler-Saison direkt aus den einzelnen Schüssen (`situation = 'Penalty'`/`'DirectFreekick'`) Schüsse und Tore — Freistöße waren vorher mangels Schussdaten tatsächlich nicht ableitbar, jetzt schon (dieselbe Verschossene-zählen-nicht-als-Schütze-Einschränkung wie bei Elfmetern gilt hier ebenso). Kapitäne sind die billigste wertvolle Eingabe überhaupt: 18 Zeilen pro Liga, danach stabil, und sie hängen direkt an der Einsatzsicherheit. Vize-Kapitän gleich mit erfassen, das ist der Rotationsindikator.

## 7. Verknüpfung kicker ↔ understat

Gemeinsame IDs existieren nicht. **Implementiert** (siehe Umsetzungsstand oben) — die folgenden Punkte sind der methodische Nachweis, keine offenen Aufgaben mehr.

**Vereinszuordnung berechnen, nicht pflegen:** Ursprünglich geplant über Anstoßzeitpunkt und Ergebnis (12 von 18 Vereinen 2025/26 allein über Ergebnisse eindeutig, Rest über einen zweiten Spieltag) — **tatsächlich umgesetzt über ein robusteres Verfahren**: pro Team die chronologische Folge aus (Heim/Auswärts, eigene Tore, Gegentore) über die ganze Saison, verglichen zwischen kicker und understat. Kein Zeitstempel-Abgleich zwischen den Quellen nötig, unempfindlich gegen die UTC-Falle unten. Ergebnis: alle 25 in 2020–2025 aufgetretenen kicker-Teams mit Konfidenz 1.0.

Prüfliste für 2025/26, vom automatischen Verfahren exakt reproduziert:

| kicker | understat | kicker | understat |
|---|---|---|---|
| tm-k00000014 | Bayern Munich | tm-k00000016 | FC Cologne |
| tm-k00000009 | Bayer Leverkusen | tm-k00000012 | Hamburger SV |
| tm-k00000032 | Eintracht Frankfurt | tm-k00000011 | VfB Stuttgart |
| tm-k00000007 | Freiburg | tm-k00015778 | RB Leipzig |
| tm-k00000018 | St. Pauli | tm-k00000024 | Wolfsburg |
| tm-k00000004 | Werder Bremen | tm-k00000017 | Borussia Dortmund |
| tm-k00000015 | Bor. M'gladbach | tm-k00003209 | Hoffenheim |
| tm-k00000062 | Union Berlin | tm-k00000091 | Augsburg |
| tm-k00011306 | FC Heidenheim | tm-k00000030 | Mainz 05 |

**Aufsteiger 2026/27 — Team-IDs verifiziert:** `tm-k00000002` = FC Schalke 04, `tm-k00000109` = SC Paderborn 07, `tm-k00000118` = SV Elversberg. Nur Schalke hat understat-Historie in unserem Fenster (2020–2025 nie in Liga 1 für Paderborn/Elversberg) — für die beiden anderen gibt es also keine xG-Vorjahresdaten, echte Lücke, kein Match-Fehler.

**`datetime` bei understat ist UTC**, nicht Berliner Zeit. Auftakt `2025-08-22 18:30:00` entspricht kickers `1755887400000`. Wer den String als Lokalzeit liest, liegt je nach Sommerzeit ein bis zwei Stunden daneben. (Für die tatsächlich verwendete Team-Zuordnung oben nicht relevant, da rein positionsbasiert verglichen — wichtig, falls doch einmal quellenübergreifend auf Zeitstempel gejoint wird.)

**Spielerzuordnung:** über den Verein vorfiltern, dann Nachname — exakt oder als zusammenhängende Token-Folge im vollen understat-Namen (nicht als roher Zeichen-Substring, siehe Fallen unten). Fallback auf `display_name`/`display_long_name`, wenn `last_name` die sehr formale kicker-Form ist (Beispiel „Fernandes da Silva Junior" vs. understat „Bernardo"). Ein **Vornamens-Veto** verhindert, dass zwei verschiedene reale Spieler mit gleichem Nachnamen (Brüder, Zwillinge) denselben understat-Kandidaten zugeschrieben bekommen. 73 von rund 500 Namen je Saison enthalten Diakritika — vor dem Vergleich unicode-normalisiert.

Zwei beim Bauen gefundene Fallen, über das Erwartete hinaus:
- Roher Zeichen-Substring matcht falsch wortübergreifend (`"is" in "kristensen"` ist wahr) — deshalb Token-Sequenz-Vergleich statt `str.contains`.
- Ohne Vornamens-Check hätten z. B. die Brüder Said/Malek El Mala denselben understat-Datensatz bekommen (nur Said hat tatsächlich understat-Daten).

Falle: Acht bis dreizehn Spieler pro Saison haben ein zusammengesetztes `team_title` wie `"Augsburg,Mainz 05"` — Wintertransfers mit über beide Vereine summierten Werten. Am Komma getrennt, für Vereinszuordnungen als unbrauchbar markiert.

**Positionen der Quellen nicht zusammenführen.** Nur die kicker-Position bestimmt die Punkte; understats Mehrfach-Code ist ein eigenes Signal (siehe 4.4).

## 8. Kennzahlen

Konsequent als **SQL-Views**, nicht im Backend — damit Notebook, Optimierer und Oberfläche dieselben Definitionen benutzen und eine Korrektur an einer Stelle reicht.

> **Umsetzungsstand:** Noch nicht als Views angelegt. Preisresiduen, Einsatzsicherheit, Ausfallgründe und xG-Differenz existieren als Python-Funktionen (`analysis_price_residuals.py`, `kaufliste_2026.py`, `webapp/data.py`) — funktional identisch, aber dreifach potenziell auseinanderlaufend (Skripte + Webapp). Nachziehen, sobald das FastAPI-Backend steht (11): einmal als View, von dort aus überall gelesen.

- Punkte pro Million
- Einsatzsicherheit: Startelf-Quote, Einsatzquote inklusive Joker, Minuten aus understat
- Streuung der Punkte pro Einsatz
- Ausfallgründe aus `missed_info`, klassifiziert in Verletzung / Sperre / sportliche Aussortierung. Ein Spieler mit 20 Startelfeinsätzen und 14 Verletzungsausfällen ist ein anderes Investment als einer mit 20 Einsätzen und 14 Bank-Nominierungen — in der Saisonsumme sind beide identisch.
- xG-Differenz (Tore minus xG) als Überperformance-Maß
- Team-Ebene: Weiße-Westen-Quote, Tore, xGA, xpts-Differenz
- Positionsarbitrage: kicker-Position gegen tatsächliche Einsatzposition (**View vorhanden**, `v_us_positionsarbitrage`, siehe 4.4 — noch nicht in ein UI übersetzt, siehe 13)

## 9. Modelle

### 9.1 Preisresiduen (Stufe 1)

Rein deskriptiv, kein Modelltraining nötig:

1. Preisübergänge bilden: `player_season` Saison N gegen N+1
2. Erwarteten Preis als Funktion der Vorsaisonleistung schätzen, Position und Alter als Kovariaten
3. Residuen für 26/27 berechnen und sortieren
4. Überperformer per xG abwerten: Punkte, die überwiegend aus Toren über xG stammen, sind nicht reproduzierbar
5. Einsatzsicherheit und Ausfallgründe als Filter darüberlegen

Beleg, dass die Preisfunktion existiert: Kane 8,5 → 10,0 Mio. bei 407 Punkten, Heuer Fernandes 2,4 → 3,2 bei 253, Ginter 3,6 → 4,2 bei 239, Kimmich 6,0 → 5,5 bei 230, Henrichs 2,2 → 1,6 bei 31, Weiser 3,2 → 2,0 bei 0. Kimmich gegen Ginter zeigt, wo die Residuen liegen.

**Bereits vorliegende Ergebnisse** (`analysis_price_residuals.py`, `kaufliste_2026.py`, alle drei Ligen): log-log-OLS je Liga (Punkte + Preis Vorjahr + Alter + Position). **R² = 0,81 (Liga 1, n=2.043), 0,75 (Liga 2, n=1.692), 0,71 (Liga 3, n=1.264)** — nach Korrektur der `999000000`-Sentinel-Falle (siehe 12), vorher 0,23/0,20/0,09. Der verbleibende unerklärte Rest ist vermutlich die in 4.1 beschriebene Potenzialeinschätzung der Redaktion, kein Modellfehler. **Nach der Aufsteiger-Kaderlücken-Korrektur (Abschnitt 2, `kmgr.ingest.derive_player_season`) unverändert neu gerechnet** — bewusst keine Verbesserung: alle rekonstruierten Zeilen haben `market_value = NULL` (aus Spieltagsdaten nicht ableitbar), und die Regression verlangt einen bekannten Marktwert auf beiden Seiten jeder Transition. Eine strukturelle, nicht schließbare Lücke, kein vergessener Lauf. Punktesummen vor den in 3.3 dokumentierten Regeländerungen wurden vor der Regression auf das aktuelle Regelwerk hochgerechnet. Ergebnisdateien: `price_residuals_2026.csv` (alle Ligen), `kaufliste_2026_liga1.csv` (nur Liga 1, inkl. Startelf-Quote/Ausfallgründe/xG-Überperformance als sichtbare, nicht automatisch verrechnete Zusatzspalten — passend zu Punkt 4 der Liste oben).

### 9.2 Punkteprognose (Stufe 4)

Erwartete Punkte je Spieler aus Punkten pro Einsatz, Minuten, Alter, Vereinswechsel, Ligawechsel und Team-Prior. Für Aufsteiger einen Übergangsfaktor aus den Liga-2- und Liga-3-Daten schätzen.

**Bereits vorliegende Ergebnisse** (`points_forecast.py`): log-log-OLS je Zielliga (Punkte Vorjahr + Alter + Alter² + Team-Tore/-Gegentore der Vorsaison + Vereinswechsel-Flag + Aufstiegs-/Abstiegs-Flag + Position). **R² = 0,52 (Liga 1, n=2.278)** — deutlich besser als das Preismodell, Vorsaisonleistung sagt die Folgesaison-Punkte erwartungsgemäß besser vorher als der Marktwert. Der **Übergangsfaktor für Aufsteiger** fällt automatisch als Regressionskoeffizient heraus (−1,11 auf Log-Skala für „aufgestiegen" in Liga 1) statt von Hand geschätzt zu werden, weil das Modell je Zielliga gefittet wird und alle historischen Wechsler automatisch in den Trainingsdaten stecken. **Bekannte Grenze:** rein statistisch aus Vorsaisondaten, keine Rückkehr-von-Verletzung-Korrektur (Beispiel Musiala: lange verletzt 2025, entsprechend niedrige Prognose 2026 trotz Weltklasse-Potenzial bei voller Fitness). Spieler ganz ohne Vorsaison-Datensatz (Eigengewächse, Auslandstransfers, echte Aufsteiger-Neuzugänge) werden **nicht stillschweigend verworfen**, sondern mit konservativer Alter/Position/Team-Prior-Schätzung und Flag `hat_vorsaison=False` ausgewiesen — ein initial zu enger Join hätte genau die interessanten günstigen Kandidaten (z. B. Damjanovic, Erevbenagie) verloren. Ergebnisdatei: `points_forecast_2026_liga1.csv`; `webapp/data.py` verallgemeinert dieselbe Logik auf alle 3 Ligen.

**Nach der Aufsteiger-Kaderlücken-Korrektur (Abschnitt 2) neu gerechnet, echte Verbesserung:** Transitionen gesamt 5.517 → 7.764 (+41 %, alle drei Ligen), Liga-1-Ziel n 2.113 → 2.278, R² 0,510 → 0,519. Liga 2/3 R² sinkt leicht (0,323→0,298 bzw. 0,245→0,225) — kein Rückschritt, sondern eine ehrlichere Zahl: vorher fehlten genau die unruhigen Auf-/Absteiger-Übergänge im Training, jetzt sind sie drin. **`hat_vorsaison` für die 2026er Aufsteiger (Schalke/Paderborn/Elversberg): 89 von 94 Spielern jetzt `True`** (vorher 17 von 95) — die restlichen 5 haben tatsächlich keine Liga-1/2/3-Historie (Nachwuchs/Ausland), das ist die korrekte konservative Restmenge.

### 9.3 Warum der naive Rucksack-Solver falsch liegt

Die richtige Zielgröße ist nicht die Summe der erwarteten Saisonpunkte aller 22, sondern die **erwartete Summe über alle Spieltage der jeweils besten aufstellbaren Elf**. Das enthält ein Maximum über Teilmengen und ist nicht linear. Folgen:

- Der Grenznutzen fällt mit der Kadertiefe. Der vierte Mittelfeldspieler zählt nur, wenn andere fehlen. Ein naiver Optimierer bezahlt ihn, als würde er jede Woche punkten, und kauft dadurch systematisch zu teure Ersatzspieler.
- Bankplätze sind Optionswert, nicht Punktewert (4.3).
- Korrelation zählt: Zwei Spieler desselben Vereins bekommen korrelierte Noten und Weiße Westen. Für die Bank schlecht — die Versicherung fällt aus, wenn der Schadensfall eintritt. Ausnahme ist der Ersatztorwart desselben Klubs.
- Formationswert: Ein über Positionen gestreuter Kader erlaubt jeden Spieltag die passende Formation.

> **Historie/Status:** `kader_optimizer.py`/`kader_optimizer_v2.py` (frühe Skripte, mittlerweile durch `kmgr.optimizer.build_squad` ersetzt) maximierten genau die hier als falsch beschriebene Zielgröße. Der Nachfolger löst das strukturell, siehe 9.4.

### 9.4 Simulator und Optimierer (Stufe 4) — erledigt

Zweistufig. Stufe eins wählt die 22, Stufe zwei stellt pro Spieltag optimal auf.

**Umgesetzt in `kmgr.optimizer.simulator` + `kmgr.optimizer.local_search`, CLI `kmgr.optimizer.build_squad`:** Statt einer separaten Verfügbarkeits-Ziehung plus parametrischer Punkteverteilung wird direkt je Spieler aus **seinen eigenen historischen `player_match.points`-Zeilen bootstrappt** (mit Zurücklegen) — das bildet Rotation, Verletzungspausen (dort stehen die 0-Punkte-Wochen schon drin) und die sprunghafte Punkteverteilung realistisch ab, ohne eine gesonderte Verfügbarkeits-Kalibrierung aus 5.1 vorauszusetzen (die noch nicht in die Simulation eingebaut ist, siehe „Bekannte Grenzen“ unten). Bei zu kurzer eigener Historie (Debütanten, Aufsteiger-Neuzugänge, < 10 Zeilen) Fallback auf einen positionsgepoolten Vorrat, multiplikativ auf die eigene Prognose (`planner.model_points_prediction`) skaliert.

Pro simuliertem Spieltag wird über die 7 zulässigen Formationen (3.2) die punktbeste zulässige Elf gewählt (vektorisiert mit NumPy: je Positionsgruppe absteigend sortieren, Top-Formation-Summe bilden, Maximum über die 7 Formationen) — genau die in 9.3 geforderte Zielgröße, nicht die Kadersumme.

Darauf lokale Suche statt exakter Optimierung: Startlösung aus dem ILP (`kmgr.optimizer.squad_solver`, die in 9.3 als falsch beschriebene Zielgröße — dient hier nur als plausibler Startpunkt), dann zufällige Tauschzüge (ein Spieler raus, ein budgetgültiger anderer derselben Position rein), bewertet an einer kleineren Simulation (Standard 300 Saisons, schnell) während der Suche, angenommen nur bei Verbesserung des **Medians** (bei Gleichstand des unteren Quartils) — Robustheit vor Erwartungswert (4.2). Abschließend eine große finale Simulation (Standard 3000 Saisons) für belastbare Kennzahlen.

**Ergebnis einer Beispielsuche** (Liga 1, 60 Tauschzüge, 3000 finale Saisons): Median **2.170** Punkte, Q25 2.109, 10.-Perzentil 2.051, bei 39,9 statt vollen 42,5 Mio. € Kosten — **höher** als die naive ILP-Punktesumme (2.007) trotz weniger Budgeteinsatz. Bestätigt empirisch die Kritik aus 9.3: die punktsummenmaximale Kaderwahl ist nicht dieselbe wie die bei echter Bester-Elf-Wertung erwartungsstärkste.

**Bekannte Grenzen:** Die "Verfügbarkeit kalibriert nach 5.1" aus der ursprünglichen Planung ist noch nicht separat in die Simulation eingebaut — der Bootstrap aus der eigenen Historie approximiert das implizit (ein Spieler, der letzte Saison oft verletzt fehlte, hat entsprechend viele 0-Punkte-Zeilen im Sample), aber ohne die feinere, LigaInsider-kalibrierte Acht-Stufen-Einsatzwahrscheinlichkeit aus 5.1 explizit zu nutzen. Kein Hintergrundjob mit Job-ID/Polling (die ursprüngliche Planung sah das für ein Backend vor) — läuft synchron als CLI-Aufruf, dauert für die oben genannten Parameter unter 2 Sekunden, ein Hintergrundjob lohnt sich erst mit dem FastAPI-Backend (11).

### 9.5 Note-Bias — was belohnt die kicker-Note wirklich? (`analysis_note_bias.py`)

Ausgangsfrage: die kicker-Note ist teils redaktionelle Einschätzung, nicht rein
mechanisch aus Statistiken abgeleitet. Lässt sich mit understat- und LigaInsider-
Prozessdaten zeigen, was sie tatsächlich belohnt — und hilft das, günstige Spieler mit
guter zugrundeliegender Qualität zu finden (4.1: „Preisresiduen messen eine Meinung")?

**Kernbefund, empirisch an 41.612 Spielzeilen mit Note (≥25 Minuten, 3.3) belegt: die
Note belohnt sichtbares Ergebnis stärker als die zugrundeliegende Prozessqualität, am
stärksten bei Angreifern.** Das tatsächliche Tor korreliert durchgängig stärker mit der
Note als das erwartbare Tor (xG):

| Position | r(Note, xG) | r(Note, Tore) | Lücke |
|---|---|---|---|
| Sturm | 0,493 | 0,688 | 0,195 |
| Mittelfeld | 0,342 | 0,472 | 0,130 |
| Abwehr | 0,199 | 0,282 | 0,083 |
| Torwart | −0,001 (eigenes xG irrelevant) | n/a (fast nie Tore) | — |

Ein OLS-Modell `Note ~ xG + xA + Minuten` (nur Prozess) erreicht R²=0,144. Mit den
tatsächlichen Toren/Assists dazu springt R² auf 0,266 — und der xG-Koeffizient fällt fast
auf null (+84 → −11), während „Tore" mit +105 dominiert: kennt man das Ergebnis, liefert
die Chancenqualität kaum noch zusätzliche Erklärkraft. Das „Glücks"-Residuum (Tore − xG)
korreliert selbst nach Herausrechnen von xG/xA/Minuten noch mit r=0,345 mit der Note —
Überperformance wird wie Skill benotet, obwohl sie saisonübergreifend **nicht**
reproduzierbar ist (r=0,03 zwischen Überperformance zweier aufeinanderfolgender Saisons,
eigene Messung). Genau das ist die ausnutzbare Lücke: Spieler mit hoher Chancenqualität,
aber (noch) nicht passender Ausbeute, werden von der Note gerade benachteiligt.

**Dasselbe Muster bei defensiven LigaInsider-Metriken** (Saison 2024/25, korrekt auf
kicker-`jahr=2024` gemappt): Weiße Weste (Torwart, klar sichtbares Ergebnis) r=+0,685,
Tacklingquote r=+0,143, Geklärte Bälle r=+0,063, Paraden r=+0,044 — laufende
Prozessarbeit wird kaum belohnt, ein binäres Ergebnis stark.

**Umgesetzt:** `analysis_note_bias.py` fittet drei Domain-Modelle (Note ~
Prozessmerkmale, gepoolt 2020–2025, `np.linalg.lstsq` wie die übrigen Analyseskripte) und
schreibt das Residuum (prognostizierte minus tatsächliche Note der Saison 2025, Basis für
die 26/27-Einschätzung) nach `planner.model_note_bias` und `exports/note_bias_2026.csv`:

- **Angriff/Mittelfeld/Abwehr** (`v_us_spiel_vs_kicker`, je Position ein eigenes Modell —
  R²=0,325 Sturm / 0,206 Mittelfeld / 0,084 Abwehr, konsistent mit der Korrelationstabelle
  oben): `Note ~ xG + xA + Minuten`.
- **Abwehr** (defensiv, LigaInsider-Rankings über `ligainsider.xref_player`): Tacklingquote,
  geklärte Bälle/90, Balleroberungen/90, abgefangene Bälle/90, Luftkampfquote — R²=0,072,
  spürbar schwächer, konsistent mit der schwachen Korrelation defensiver Prozessmetriken.
- **Torwart**: Weiße-Weste-Quote, Paraden/90, Elfmeter-/Großchancen-/Strafraumquote —
  R²=0,281, von der Weiße-Weste-Quote dominiert (Koeffizient +72,6, mit Abstand größter
  Einzeleffekt aller drei Modelle).

Ein Abwehrspieler bekommt bewusst **zwei** Domain-Zeilen (Angriffsbeteiligung UND
Defensivarbeit) — keine Priorisierung zwischen beiden.

**Verknüpfung Ranking↔kicker vorher nicht vorhanden, jetzt größtenteils gelöst:**
`ligainsider_ranking_ingest.py --match` (neue Funktion `match_ranking_players()`, nutzt
`ligainsider_confirm.normalize_name()` wieder) hat 692 von 743 Ranking-Spielern (93 %)
automatisch über Namens-/Vereinsabgleich mit `pl-k...` verknüpft, `methode='name+
verein_auto'` — bewusst von `'manuell'` unterscheidbar, weil es dafür (anders als bei
Meldungen) **keine Bestätigen-Stufe** gibt: tauglich für Analyse/Kaufkandidaten, nicht für
automatisierte Kaderentscheidungen. Überschreibt nie eine bestehende Zuordnung.

**Beim Bauen gefundene Falle, nicht nur vermutet, sondern am falschen Ergebnis erkannt:**
`ligainsider.ranking.saison` im Format `'2024-2025'` entspricht kicker-`season.jahr=2024`
(Startjahr der Saison), NICHT 2025 — analog zu `understat_match.season`. Ein erster
Testlauf mit der falschen Zuordnung lieferte spürbar schlechtere Matchraten UND ein
falsches (negatives) Vorzeichen bei der Weiße-Weste-Note-Korrelation — das falsche
Vorzeichen war das eigentliche Warnsignal, nicht nur eine niedrigere Zahl.

**Bekannte Grenzen:** keine Team-Stärke-Kontrollvariable (ein Abwehrspieler in einem
starken Team könnte allein dadurch bessere Werte UND bessere Noten bekommen, ohne dass
das ursächlich zusammenhängt) — nicht korrigiert, nur benannt. Abwehr/Torwart-Modelle
auf spürbar kleinerer Stichprobe (Torwart nur ~17-20 Spieler je Saison ligaweit) als das
Angriffsmodell, entsprechend weniger belastbar. Kein UI, keine Anbindung an
`v_kaufliste` — reine Analyse/Export in diesem Durchlauf.

### 9.6 Gesamteinschätzung und Einsatzzeit (`analysis_gesamteinschaetzung.py`, `analysis_einsatzzeit.py`)

Die Punkteprognose aus 9.2 allein reicht für den Kaderbau nicht: sie sagt, was ein
Spieler *bei normalem Verlauf* holt, nicht wie sicher er überhaupt spielt und nicht, ob
die kicker-Note ihn systematisch über- oder unterbewertet.
`analysis_gesamteinschaetzung.py` führt drei Bestandteile zu einer Zahl je Spieler
zusammen und schreibt sie nach `model_gesamteinschaetzung`:

```
punkteausbeute_final = max(0, punkte_basis + punkte_notekorrektur + punkte_qualitativ_delta)
```

- **`punkte_basis`** — die Prognose aus `model_points_prediction` (9.2).
- **`punkte_notekorrektur`** — das Note-Bias-Residuum aus 9.5, mit `0,04 Punkte je
  Residuumseinheit` (Rohnotenskala 100–600, **nicht** Note 1,0–6,0) in Punkte übersetzt
  und mit der Konfidenz skaliert. Die Domain `'spielebene'` **ersetzt** die älteren
  Domains, statt zu ihnen addiert zu werden — sonst zählt derselbe Effekt zweimal.
- **`punkte_qualitativ_delta`** — Zu-/Abschlag aus der `talent`-Annotation über
  `QUALITATIV_DELTA`, ebenfalls mit der Konfidenz skaliert.

Spieler mit `einsatzverein = 'KEINER'` (Ligaabgang, siehe 6) werden hart auf 0 gesetzt:
Nach Regel 3.6 bleiben sie im Kader wählbar, können aber nicht mehr punkten.

`analysis_einsatzzeit.py` schätzt daneben per Logit-Regression die erwartete Startelf-
und Einsatzquote und verdichtet sie zu einem `einsatzsicherheit_score` (0–100) in
`model_einsatzzeit_prediction`. Er geht **nicht** in die Punktzahl ein, sondern ist eine
zweite, unabhängige Achse für Regel 5 (im 0,5-Mio.-Segment zählt Einsatzwahrscheinlichkeit
mehr als Qualität).

### 9.7 Annotationspipeline — woher die Rolleneinschätzungen kommen

Die `talent`-Annotation ist kein Beiwerk, sondern entscheidet in
`analysis_points_forecast.py` mit, **welcher Modellpfad** für einen Spieler gilt
(Stammspieler-Basislinie statt Übergangsregression bei Torhütern und Aufsteigern, siehe
12). Eine fehlende Annotation ist deshalb keine neutrale Aussage — sie ist eine
ungeprüfte. Ziel ist Vollständigkeit: **alle** Liga-1-Spieler der Zielsaison haben eine.

Drei Skripte, absteigend nach Belegqualität:

1. **`annotate_startelf_ligainsider.py`** — die voraussichtlichen Startelf-Aufstellungen
   aller 18 Vereine zum 1. Spieltag, als Datenstruktur im Modul hinterlegt und über eine
   umlaut-/akzentnormalisierende Namensfunktion **mit Vereinsbeschränkung** zugeordnet.
   Mehrdeutige Namen werden bewusst NICHT geschrieben, sondern gemeldet (Fall „Becker" bei
   Schalke, „El Mala" in Köln) — dieselbe Lehre wie bei `torwart_trio`: nicht raten,
   melden. Startelf → `gesetzt`, benannte Alternative → `aufwaerts`, Sonderlagen
   (angeschlagen, offenes Duell, Langzeitverletzung) überschreiben beides.
2. **Einzelrecherche per Websuche** über `annotate_talent.py` für Fälle, in denen die
   Prognose der Vorsaison widerspricht — konkret alle Spieler mit ≥24 Startelfeinsätzen,
   die nicht mehr in der Startelf stehen (Andrich, Romulo, Theate, Scally, Hranáč …).
3. **`annotate_kadertiefe.py`** — der Rest, abgeleitet aus Startelfprognose plus
   Startelfeinsätzen der Vorsaison. **Bewusst nicht pauschal `rotation`:**
   `P_STARTELF['rotation'] = 0,40` ist für einen dritten Torhüter viel zu hoch — gemessen
   hebt eine Rotations-Annotation einen 0,8-Mio.-Torhüter von 5 auf 29 erwartete Punkte,
   also eine Aufwertung durch Nichtwissen. Torhüter werden deshalb nach Vereinsrang
   eingestuft (Nr. 2 → `rotation`, Nr. 3+ → `abgeschlagen`), Feldspieler nach
   Startelfeinsätzen der Vorsaison.

Konfidenzen der abgeleiteten Stufe liegen bei 45–65, weil eine Startelfprognose eine
**Momentaufnahme des 1. Spieltags** ist. Alles wird historisiert (`gueltig_ab`/
`gueltig_bis`), nie überschrieben — damit ist am Saisonende auswertbar, wie gut die
Einschätzungen vom Vortag des Saisonstarts waren.

### 9.8 Kaderbau-Grundlage (`optimizer_kaderbasis.py`)

Materialisiert zwei Tabellen, damit nicht jeder Optimierungslauf denselben Pool neu und
womöglich anders zusammenbaut (Begründung im Moduldocstring und in 6):

- **`kader_kandidat`** — je Spieler eine Zeile mit rund zwei Dutzend Merkmalen aus vier
  angehängten Datenbanken, inklusive der **liga-gefilterten** Bootstrap-Kennzahlen und
  einem `hat_echte_historie`-Flag. Letzteres macht sofort sichtbar, wessen Werte gemessen
  und wessen geschätzt sind.
- **`torwart_trio`** — für **jeden** Verein mit mindestens drei Torhütern das beste Trio,
  per Konstruktion vollständig; `kicker_validate.py` (Prüfung 7) schlägt Alarm, wenn ein
  Verein fehlt.

Reihenfolge der Batchläufe nach jeder Datenänderung:

```
python3 analysis_note_bias.py
python3 analysis_points_forecast.py
python3 analysis_einsatzzeit.py
python3 analysis_gesamteinschaetzung.py
python3 optimizer_kaderbasis.py
python3 kicker_validate.py
```

## 10. Regel-Audit (Stufe 0, blockiert alles andere) — erledigt

Wenn die Punkteregeln nicht in allen Saisons gleich sind, ist jede saisonübergreifende Auswertung falsch — und zwar unauffällig falsch. Erwartete Werte stehen in 3.3.

```sql
-- Abdeckung
SELECT s.liga, s.jahr,
       COUNT(DISTINCT m.match_id) AS spiele,
       COUNT(DISTINCT pm.player_id) AS spieler,
       COUNT(*) AS zeilen,
       SUM(m.home_score IS NULL) AS spiele_ohne_ergebnis
FROM season s
JOIN match m ON m.season_id = s.season_id
LEFT JOIN player_match pm ON pm.match_id = m.match_id
GROUP BY 1, 2 ORDER BY 1, 2;

-- Notentabelle: Verstöße gegen (3,5 − Note) × 4
SELECT s.liga, s.jahr, COUNT(*) AS verstoesse
FROM player_match pm
JOIN match m ON m.match_id = pm.match_id
JOIN season s ON s.season_id = m.season_id
WHERE pm.grade IS NOT NULL
  AND pm.pts_grade <> (350 - pm.grade) * 4 / 100
GROUP BY 1, 2 ORDER BY 1, 2;

-- Torpunkte pro Position, je Saison
SELECT s.jahr, s.liga, ps.position,
       pm.pts_goals / pm.goals AS pkt_pro_tor, COUNT(*) AS faelle
FROM player_match pm
JOIN match m ON m.match_id = pm.match_id
JOIN season s ON s.season_id = m.season_id
JOIN player_season ps ON ps.player_id = pm.player_id AND ps.season_id = s.season_id
WHERE pm.goals > 0
GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3;

-- Konstanten
SELECT s.jahr, s.liga,
       GROUP_CONCAT(DISTINCT pm.pts_starter) AS starter,
       GROUP_CONCAT(DISTINCT pm.pts_joker)   AS joker,
       GROUP_CONCAT(DISTINCT pm.pts_assists / NULLIF(pm.assists, 0)) AS assist,
       GROUP_CONCAT(DISTINCT pm.pts_clean_sheet) AS weisse_weste,
       GROUP_CONCAT(DISTINCT pm.pts_cards)   AS karten
FROM player_match pm
JOIN match m ON m.match_id = pm.match_id
JOIN season s ON s.season_id = m.season_id
GROUP BY 1, 2 ORDER BY 1, 2;
```

**Ergebnis, gegen die volle Datenbank gelaufen (21 Saisons, alle 3 Ligen):** Bruch zwischen 2020/21 und 2021/22 bei `starter` (2 → 4) und `joker`/Assist (1 → 2, letzteres allerdings erst 2024/25, nicht schon 2021/22 — siehe 3.3-Fußnote, hier präziser als ursprünglich erwartet). In dieselbe Saison 2021/22 fallen die Abschaffung des Vereinslimits und die Freigabe von Aufstellungsänderungen während des Spieltags. **2020/21 liegt damit jenseits eines Regelbruchs** — Punktesummen und optimale Kaderstrukturen von damals sind nicht vergleichbar. Note, Zu-Null- und Kartenbonus sowie Torpunkte nach Position: über alle 21 Saisons und alle 3 Ligen ohne Ausnahme konstant.

Weitere Störfaktoren: fünf Wechsel statt drei (seit 2020, mehr Joker-Punkte im Umlauf) und Geisterspiele 2020/21 sowie teils 2021/22 mit kleinerem Heimvorteil.

Historienlänge je Modell: Preisfunktion und Punkteprognose ab 2021/22 über alle Saisons, mit Saison als Variable — **in den bereits gebauten Modellen (9.1/9.2) stattdessen auf das aktuelle Regelwerk hochgerechnet und der volle Zeitraum ab 2020/21 verwendet**, methodisch gleichwertig zur hier vorgeschlagenen Einschränkung, aber mit mehr Trainingsdaten. Team-Prior aus xG nur die letzte, höchstens die letzten zwei Saisons — Team-Kennzahlen altern schnell.

## 11. Oberfläche

**Entscheidung: FastAPI-Backend plus React-Frontend, Design-System „Athlete Console", Chart.js.** Das dunkle Leitwarten-Theme passt inhaltlich: Kaderplanung unter Nebenbedingungen ist eine Leitwarte.

> **Umsetzungsstand: gebaut und getestet.** Backend `src/kmgr/api/` (FastAPI, Router je Seite: `spieler.py`, `kader.py`, `meldungen.py`, `status.py`, `vereine.py`, `neulinge.py`, `spieltag.py`), Frontend `frontend/` (Vite+React+TS, `design/`-CSS eingebunden, Chart.js für Streudiagramm/Verteilungsbalken/Histogramm). Alle sieben Seiten aus `design/PAGES.md` existieren; Produktivauslieferung (`npm run build`, FastAPI liefert `frontend/dist` per `StaticFiles`+SPA-Fallback) end-to-end verifiziert. Der frühere Streamlit-Prototyp (`webapp/`) bleibt als Referenz im Repo, wird nicht weiterentwickelt — seine Modell-/Solver-Logik war bereits backend-technologieunabhängig in `kmgr.analysis`/`kmgr.optimizer` ausgelagert und wird von der neuen API direkt wiederverwendet, nicht neu geschrieben.

**Die Spielertabelle ist die Anwendung.** Rund 500 Zeilen, viele abgeleitete Spalten aus den Views (Punkte/Mio, Startelf-Quote, Minuten, xG-Differenz, Preisresiduum, Ausfalltage nach Grund), sortier- und filterbar, mit Spaltenauswahl. Wenn das schnell und flüssig ist, ist das Werkzeug fertig; alles andere ist Zugabe.

**Der Kader-Editor lebt daneben, nicht auf einer eigenen Seite.** Permanent sichtbar: Restbudget, belegte Slots je Position (3/7/7/5), Gültigkeits-Indikator. Klick in der Tabelle fügt hinzu, Klick im Kader entfernt. Genau diese Sichtbarkeit macht aus Buchhaltung ein Werkzeug zum Ausprobieren.

**Szenarien statt eines Kaders.** Mehrere benannte Entwürfe speichern und nebeneinander vergleichen.

**Annotationen erfassen, wo man ohnehin ist:** eine Schublade an der Spielertabelle, die beim Klick auf eine Zeile aufgeht. Ausnahme ist die Ersterfassung von Kapitänen und Schützen — die läuft vereinsweise, dafür ein eigener Durchlauf über die 18 Klubs.

**Datenpflege-Seite:** pro Quelle der letzte Abrufzeitpunkt, Buttons für Saisondatei, einzelne Spieltage, understat und LigaInsider, darunter die Ausgabe der Validierungsabfragen aus Abschnitt 10. Der Ingest bleibt CLI, das Backend startet ihn nur als Hintergrundtask. Anzeigen, ob ein erneut geladener Payload sich inhaltlich geändert hat — kicker korrigiert Auswertungen nachträglich.

**Prüfliste für Meldungen:** die Bestätigungsstufe aus 5.1, mit Massenbestätigung.

**Spieltags-Cockpit (Stufe 5):** eigene Elf gegen die gemeldeten Aufstellungen, Tauschvorschläge für Spieler, deren Partie noch nicht angepfiffen ist. Ab dem ersten Spieltag der Bildschirm, der wirklich benutzt wird.

## 12. Fallen und korrigierte Annahmen

Damit sie nicht wieder eingeschleppt werden:

- **Assists geben aktuell (2024/25, 2025/26, vermutlich 2026/27) 2 Punkte, nicht 1.** Der Kader ist **3/7/7/5**, nicht 3/6/8/5. Eine abgerufene Live-Fassung der Regelseite war fehlerhaft; maßgeblich sind die hochgeladenen Dokumente. **Ergänzung aus dem Regel-Audit:** „nicht 1" gilt nicht rückwirkend — 2020/21 bis 2023/24 war der Assist-Bonus tatsächlich +1, gemessen an den echten `player_match`-Daten, nicht an einer Regelseite. Beim Poolen historischer Punktesummen weiterhin auf diesen Bruch achten (siehe 3.3-Fußnote).
- **Marktwerte ändern sich innerhalb einer Saison nicht.** Die frühere Vermutung eines Live-Snapshots war falsch, sie stützte sich auf Bild-URLs, die nur der Bilderdienst aktualisiert.
- Was tatsächlich vom Abrufzeitpunkt abhängt: `ratingBreakDown` in der Saisondatei der **laufenden** Saison enthält die Bilanz der **Vorsaison**, bis der erste Spieltag gespielt ist. `player_match` deshalb ausschließlich aus Spieltagsdateien füllen.
- `null` ≠ `0` in `ratingBreakDown`: `null` heißt „keine Vorsaison-Historie in dieser Liga" (Aufsteiger, Auslandszugänge), `0` heißt „war da, hat nichts geholt". Nicht mit `COALESCE(x, 0)` einebnen.
- Position und Verein sind **Saison-Attribute** (Gnabry 25/26 `MIDFIELDER`, 26/27 `FORWARD`).
- Noten sind Integer × 100 (`318` = 3,18).
- Die Spielerliste einer Spieltagsdatei enthält beide Mannschaften gemischt, ohne Vereinsangabe.
- **Manche Spieler haben zwei `player_season`-Zeilen im selben Jahr** — eine für die erste Mannschaft, eine für die Reserve (z. B. „VfB Stuttgart II" in Liga 3). Ohne Deduplizierung (niedrigste Liga-Nummer gewinnt) vermischt jeder Saison-zu-Saison-Join Erstmannschafts- mit Reserve-Statistiken.
- **Auffällige Aufsteiger sind nicht automatisch ein Datenfehler.** Schalke 04, SV Elversberg und SC Paderborn als 2026/27-Aufsteiger sahen zunächst nach falscher Team-Zuordnung aus (Schalke seit Jahren 2. Liga) — sind aber real (Schalke Meister, Elversberg Vizemeister, Paderborn Relegationssieger 2. Liga 2025/26, per Websuche verifiziert). Vor jedem „das muss ein Bug sein" gegenprüfen, nicht raten.
- **Ein zu enger Join verwirft interessante Spieler.** Der erste Punkteprognose-Lauf jointe per INNER JOIN auf die Vorsaison und verlor dadurch alle Spieler ohne 2025er-Datensatz — gerade Eigengewächse und Neuzugänge, oft die günstigsten Kandidaten. Seitdem LEFT JOIN von der vollen Zielkader-Grundgesamtheit aus, mit `hat_vorsaison`-Flag statt stillem Verwerfen.
- **`marketValue: 999000000` ist ein Sentinel, kein echter Marktwert.** Vom Nutzer entdeckt (unrealistisch hohe Werte in der DB aufgefallen), gegen die Rohdaten verifiziert: tritt ausschließlich bei Spielern mit leerem `ratingBreakDown` auf (kein Vorsaison-Datensatz — dieselbe Situation wie Falle 2, nur beim Marktwert statt bei den Ratings, kicker verwendet hier aber `999000000` statt `null`). Betraf 395 `player_season`-Zeilen über alle Saisons (nur 9 davon in der aktuellen Saison 2026, der Rest in der Preismodell-Trainingshistorie 2020–2025) — und **hat das Preisresiduen-Modell massiv verzerrt**: R² sprang nach der Korrektur von 0,23/0,20/0,09 auf **0,81/0,75/0,69** (Liga 1/2/3). `kmgr.ingest.kicker._normalize_market_value` wandelt den Sentinel jetzt beim Ingest in `NULL`; die bereits geladene DB wurde einmalig per `UPDATE` nachkorrigiert, Preis- und Kaufliste-Jobs liefen neu. Die Punkteprognose war nicht betroffen (nutzt `market_value` nicht als Prädiktor). **Lehre:** ein unrealistisch aussehender Wert in der DB ist eher ein echter Quellen-Sentinel als ein Ingest-Bug — aber unbedingt gegen die Rohdaten verifizieren und dann konsequent auf `NULL` normalisieren, nicht als Ausreißer stehen lassen.

- **Die Übergangsregression ist für Torhüter strukturell unbrauchbar.** Sie gibt der Position den negativsten Dummy von allen (DEF/MID/FOR liegen +0,43 bis +0,51 auf der Log-Skala darüber): 206 Punkte Vorsaison ergaben für einen Torwart 82, für einen Mittelfeldspieler 137 — genau verkehrt herum. Ursache ist die Zweigipfligkeit: wer spielt, holt viel, wer nicht spielt, holt nichts, und die log-lineare Regression mittelt beide Gipfel über die vielen punktlosen Ersatztorhüter hinweg. Real gemessen an 37 Torwart-Stammsaisons 2021–2024: Median 210 Punkte, 62 % bleiben Stammspieler — die **höchste** Beständigkeit aller Positionen. Torhüter mit recherchierter Rolle laufen deshalb über die Stammspieler-Basislinie, nicht über die Regression.
- **Eine Liga-2-Vorsaison ist kein Liga-1-Prädiktor — auch nicht mit Aufsteiger-Dummy.** Die Dummy fängt den *durchschnittlichen* Aufsteiger auf, nicht einen mit belegtem Stammplatz. Aufgefallen an den Aufsteiger-Torhütern Karius, Noll und Kristof: alle als gesetzte Nummer eins recherchiert (Konfidenz 80), aus der Regression aber 25–34 Punkte. Dieselbe Falle wie der fehlende Liga-Filter im Simulator (Liga-2/3-Punkte zählten wie Bundesligapunkte).
- **Der Anti-Shrinkage-Blend darf nur nach der Regression laufen.** Der 50/50-Blend mit dem Dreijahres-Prior (9.2, Punkt 2) korrigiert die Schrumpfung der *Regression*. Läuft die Prognose über die Stammspieler-Basislinie, ist sie nie durch die Regression gegangen — und der Prior misst genau die Reservistenzeit, aus der der Spieler gerade herauskommt. Gemessen an Werders Karl Hein: 142 Punkte aus der Basislinie, durch den Blend auf 80 halbiert, die Korrektur also zur Hälfte wieder aufgehoben.
- **Eine Vorsaison mit wenigen Startelfeinsätzen misst Einsatzzeit, nicht Qualität.** Für einen Spieler mit 5–14 Starts, der für die neue Saison als Stammspieler recherchiert ist, unterschätzt die rohe Saisonsumme die Folgesaison um 84 Punkte (gemessen an 40 solchen Fällen 2021–2024). Die Fortschreibung „Punkte je Start × 28" senkt den Bias auf 27 und den MAE von 84 auf 51.
- **Eine Trio-Heuristik kann die eigentliche Nummer eins herausoptimieren.** Die Regel „bester Torhüter plus die zwei billigsten" ließ beim VfB Stuttgart (vier Torhüter) ausgerechnet Dennis Seimen draußen, weil er als Verletzter zum 1. Spieltag die schwächere Prognose hatte. Das Trio kostete 1,8 statt 3,9 Mio., deckte aber 29 von 34 Spieltagen nicht ab. Vom Nutzer gefunden. Seitdem werden **alle** Dreier-Teilmengen aufgezählt (bei ≤5 Torhütern maximal 10 Kombinationen) und ein Trio wird nach der Summe der Punkte **aller drei** bewertet — innerhalb eines Vereins schließen sie einander aus, ihre Saisonerwartungen liegen also auf disjunkten Zeiträumen. Erst damit fällt ein Trio ohne den echten Stammtorwart im Vergleich durch. **Lehre, dieselbe wie beim 5-von-18-Trio-Sweep:** aufzählen statt heuristisieren, wo die Kombinatorik es zulässt.
- **Nur 25–36 % der Neuzugänge werden im ersten Jahr Stammspieler.** Gemessen an 689 Spielern mit ihrer ersten Liga-1-Saison 2021–2025 — selbst über 3,0 Mio. Marktwert nur 36 %. Wer es wurde, kam im Median auf 150–165 Punkte, wer nicht, auf 48–72. `P_STARTELF['gesetzt'] = 0,85` liegt damit weit über der Basisrate und ist nur gerechtfertigt, wenn die Recherche echte Stammspieler deutlich besser trifft als der Marktwert allein. Ungeprüft; die Historisierung der Annotationen macht die Auswertung am Saisonende möglich.

## 13. Offene Punkte

- **`P_STARTELF['gesetzt'] = 0,85` ist ungeprüft** und liegt weit über der historischen Basisrate von 25–36 % (siehe 12). Am Saisonende gegen die historisierten Annotationen vom 26.08.2026 auswerten: Anteil der `gesetzt`-Einstufungen, die tatsächlich ≥24 Startelfeinsätze erreicht haben.
- **`torwart_trio.trio_punkte` ist eine Obergrenze, keine Prognose.** Die drei Einzelprognosen entstehen unabhängig und partitionieren die Saison nicht sauber (ein `gesetzt`-Keeper mit P 0,85 und ein `aufwaerts`-Vertreter mit P 0,65 ergeben zusammen mehr als eine Saison). Wo der Wechsel belegt ist (Stuttgart), trifft die Summe zu; sonst überschätzt sie. Für die Reihenfolge unkritisch, weil der Stammkeeper das Verhältnis dominiert.
- **Offene Transfers zum Datenstand 26.08.2026** (Fenster schließt am 31.08.): Atubolus Leihe nach Frankfurt ist eingefädelt, aber nicht offiziell; zu Zetterers Wechsel nach Leeds widersprechen sich SPORT1-Meldung und Berater-Dementi. Beide sind als `einsatzverein`-Annotation mit abgesenkter Konfidenz (60 bzw. 55) hinterlegt und nach Transferschluss nachzuziehen.
- Simulator nutzt den eigenen `player_match`-Bootstrap als Verfügbarkeits-Näherung; die in 5.1 vorgesehene, gegen die Historie kalibrierte Acht-Stufen-Einsatzwahrscheinlichkeit aus dem LigaInsider-Statusvokabular ist noch nicht eingebaut.
- `kmgr.ligainsider.confirm` deckt aktuell nur Namens-/Vereinsabgleich für neue Zuordnungen ab; Liga 2/3 wurden beim Test nicht abgerufen (nur Liga 1).
- Startelf-Prognosen: LigaInsider führt eine Serie „Top-Elf-Prognose" je Verein, Struktur noch nicht untersucht.
- Prüfen, ob Kaderaufteilung und Formationsliste im Spiel selbst mit den Dokumenten übereinstimmen.
- understat-Daten für Paderborn/Elversberg fehlen strukturell (nie in Liga 1 im 2020–2025-Fenster) — erst ab laufender Saison 2026/27 verfügbar, sobald understat diese nachträgt.
- Ungeprüft, ob understat historische xG-Werte mit dem jeweils aktuellen Modell nachrechnet — Test: eine alte Saison jetzt und in einigen Monaten ziehen und vergleichen.
- Torwart-Torbonus (+6) nicht aus eigenen Daten verifizierbar (zu wenige Beobachtungen), nur aus dem Regelwerk übernommen.
- Docker-Image nicht real gebaut/getestet (Docker-Daemon in dieser Umgebung nicht verfügbar) — nur die Installationsschritte einzeln nachvollzogen (`pip install`, `npm ci && npm run build`, `uvicorn` gegen `frontend/dist`). Vor Produktivnutzung einmal `docker compose build` + `docker compose up` gegenprüfen.
- `kmgr.analysis.price_residuals`/`points_forecast` laufen weiterhin nur Liga 1 (Punkteprognose) bzw. alle 3 Ligen (Preisresiduen) — nicht erweitert, da nicht Teil des Auftrags.
- Frontend-Bundle ist mit ~507 KB (gzip ~163 KB) über Vites Standard-Warnschwelle (Chart.js macht den Großteil aus) — funktional unproblematisch, aber Code-Splitting (`dynamic import()` je Seite) wäre eine spätere Verbesserung.
- „Vereine" ist gebaut, aber das Abbruchkriterium aus `design/PAGES.md` ist noch nicht neu bewertet worden (steht erst an, wenn echte Kapitäns-/Schützen-Daten erfasst wurden).
- Spieltag-Seite zeigt bislang nur den Vor-Saisonstart-Leerzustand; die eigentliche Aufstellungslogik (`/api/spieltag`) ist ein Platzhalter.
- Node.js war in dieser Umgebung nicht vorinstalliert, wurde per `brew install node` (v26) nachgerüstet — bei einem Rebuild der Entwicklungsumgebung entsprechend einplanen.
- understat-Spiel-/Schussebene liegt jetzt in `data/understat.db` mit Auswertungs-Views (`v_us_*`, siehe Abschnitt 2/4.4/6) — bewusst nur Ingest+SQL, kein UI in diesem Durchlauf. Positionsarbitrage- und Standard-Vorschläge (`v_us_positionsarbitrage`, `v_us_standards`) sind damit erstmals abfragbar, aber weder auf einer Seite sichtbar noch an die Annotationen (`elfmeter`/`freistoss`) angebunden.

## 14. Nicht-Ziele

Kein SaaS, kein Hosting fremder Daten, keine Anbindung von Quellen aus Abschnitt 5, die Scraping untersagen. Ergebnis ist ein lokales Werkzeug zur Entscheidungsunterstützung.
