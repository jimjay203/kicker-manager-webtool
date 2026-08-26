"""Sicherheitsnetz für Ingest-Läufe: Backup vor jedem Lauf (`backup_db()`,
wiederverwendet sowohl für kicker_ingest.py als auch für ligainsider_scraper.py
vor jedem Sammeln-Lauf) plus eine kicker-spezifische Plausibilitätsprüfung,
die gezielt zwischen zwei äußerlich gleich aussehenden Fällen unterscheidet:

- **Erwarteter Umbruch**: player_season einer noch nicht gestarteten Saison
  spiegelt bis zum ersten Spieltag exakt die Vorsaison (PROJECT_CONTEXT.md
  Abschnitt 2). Sobald echte Spieltagsdaten einlaufen, ersetzt ein einziger
  Ingest-Lauf diesen Spiegel schlagartig durch kleinere, echte Werte --
  gewollt, aber ein harter Rückgang in den Summenwerten.
- **Kaputter Rückgang**: derselbe Rückgang, verursacht durch einen
  fehlerhaften/unvollständigen Abruf. `ON CONFLICT DO UPDATE` in
  kicker_ingest.py würde beides unterschiedslos committen.

Ohne den Vorsaison-Spiegel als Sonderfall zu erkennen, wäre jede Schwelle
entweder zu lasch (verpasst kaputte Läufe im Umbruchsmoment) oder zu
streng (blockiert den Saisonstart jedes Jahr aufs Neue).
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("ingest")

# Anteil der Spieler, ab dem der aktuell gespeicherte Stand als "spiegelt
# noch die Vorsaison" gilt -- bewusst nicht 100 %, weil einzelne Spieler
# schon vor Saisonstart abweichen können (Neuzugänge ohne Vorsaison-Zeile,
# siehe hat_vorsaison=0 im Webtool).
MIRROR_MAJORITY_RATIO = 0.7

# Schwellen für die "sieht kaputt aus"-Prüfung, nur relevant, wenn die
# Saison laut (a) bereits als live erkannt ist.
MIN_PLAYER_RATIO = 0.9
MIN_RATING_SUM_RATIO = 0.9


@dataclass
class PlausibilityResult:
    warnings: list[str] = field(default_factory=list)
    blocking: bool = False

    def log_all(self) -> None:
        for w in self.warnings:
            (log.error if self.blocking else log.warning)(w)


def backup_db(db_path: Path, backup_dir: Path, keep: int = 10) -> Path | None:
    """Konsistenter Snapshot von db_path nach backup_dir, WAL-sicher über
    die eingebaute sqlite3-Backup-API (kein shutil.copy -- das könnte bei
    aktivem WAL-Modus einen inkonsistenten Zwischenstand kopieren).

    Gibt None zurück, wenn db_path noch nicht existiert (Erstanlage, kein
    Fehler) statt eine leere Backup-Datei anzulegen.
    """
    if not db_path.exists():
        return None

    backup_dir.mkdir(parents=True, exist_ok=True)
    # Mikrosekunden mit im Namen, damit mehrere Backups innerhalb derselben
    # Sekunde (z. B. in Tests oder bei schnell aufeinanderfolgenden Läufen)
    # nicht denselben Dateinamen erzeugen und sich gegenseitig überschreiben.
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S.%fZ")
    dest = backup_dir / f"{db_path.stem}_{timestamp}{db_path.suffix}"

    src_conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dest_conn = sqlite3.connect(dest)
    try:
        src_conn.backup(dest_conn)
    finally:
        dest_conn.close()
        src_conn.close()

    _prune_backups(db_path, backup_dir, keep)
    log.info("[backup] %s", dest)
    return dest


def _prune_backups(db_path: Path, backup_dir: Path, keep: int) -> None:
    pattern = f"{db_path.stem}_*{db_path.suffix}"
    snapshots = sorted(backup_dir.glob(pattern), key=lambda p: p.name)
    for old in snapshots[:-keep] if keep > 0 else snapshots:
        old.unlink()


def _season_is_mirroring_previous_year(conn: sqlite3.Connection, season_id: str, liga: int, jahr: int) -> bool:
    """True, wenn der AKTUELL gespeicherte Stand von season_id noch die
    Vorsaison spiegelt (dokumentiertes Muster vor Saisonstart) -- Mehrheit
    der Spieler mit rating_sum identisch zur jahr-1-Zeile desselben
    Spielers. Kein Zeilen in player_season für season_id => Erstanlage,
    zählt nicht als Spiegel (nichts zu vergleichen)."""
    prev_season_id = f"se-k{liga:04d}{jahr - 1:04d}"
    row = conn.execute(
        """
        SELECT COUNT(*) AS n,
               SUM(CASE WHEN cur.rating_sum IS NOT DISTINCT FROM prev.rating_sum THEN 1 ELSE 0 END) AS matching
        FROM player_season cur
        JOIN player_season prev
          ON prev.player_id = cur.player_id AND prev.season_id = ?
        WHERE cur.season_id = ?
        """,
        (prev_season_id, season_id),
    ).fetchone()
    n, matching = row[0], row[1] or 0
    if not n:
        return False
    return (matching / n) >= MIRROR_MAJORITY_RATIO


def check_season_plausibility(
    conn: sqlite3.Connection, season_id: str, liga: int, jahr: int, new_data: dict
) -> PlausibilityResult:
    """Vergleicht den neu abgerufenen Saison-Payload gegen den aktuell in
    der DB gespeicherten Stand für season_id, BEVOR geschrieben wird (der
    Aufrufer muss dies innerhalb der offenen Transaktion vor dem COMMIT
    aufrufen, damit conn noch den alten Stand sieht)."""
    old = conn.execute(
        """
        SELECT COUNT(*) AS players, COALESCE(SUM(rating_sum), 0) AS rating_sum_total,
               (SELECT matchdays FROM season WHERE season_id = ?) AS matchdays
        FROM player_season WHERE season_id = ?
        """,
        (season_id, season_id),
    ).fetchone()
    old_players, old_rating_sum, old_matchdays = old[0], old[1], old[2]

    new_players_list = new_data.get("players", [])
    new_players = len(new_players_list)
    new_rating_sum = sum((p.get("ratingBreakDown") or {}).get("ratingSum") or 0 for p in new_players_list)
    new_matchdays = len(new_data.get("rounds", []))

    result = PlausibilityResult()

    if old_players == 0:
        # Erstanlage dieser Saison -- nichts zum Vergleichen, kein Risiko.
        return result

    was_mirroring = _season_is_mirroring_previous_year(conn, season_id, liga, jahr)

    if new_matchdays < (old_matchdays or 0):
        result.warnings.append(
            f"{season_id}: Spieltagszahl sinkt ({old_matchdays} -> {new_matchdays}) -- Saisons werden nicht kürzer."
        )
        result.blocking = True

    player_ratio = new_players / old_players if old_players else 1.0
    if player_ratio < MIN_PLAYER_RATIO:
        result.warnings.append(
            f"{season_id}: Spieleranzahl fällt von {old_players} auf {new_players} "
            f"({player_ratio:.0%} des vorherigen Stands, Schwelle {MIN_PLAYER_RATIO:.0%})."
        )
        result.blocking = True

    rating_ratio = (new_rating_sum / old_rating_sum) if old_rating_sum else 1.0

    if was_mirroring and rating_ratio < MIN_RATING_SUM_RATIO:
        # Erwarteter Umbruch: der Vorsaison-Spiegel wird durch echte,
        # kleinere Live-Werte ersetzt. Nicht blockieren, aber laut genug
        # loggen, dass klar ist: jetzt kicker_derive_player_season.py und
        # die Analyse-Jobs (price_residuals/points_forecast/kaufliste/
        # note_bias) neu laufen lassen, die Eingabedaten haben sich
        # gerade grundlegend geändert.
        result.warnings.append(
            f"{season_id} ist jetzt live -- Summe rating_sum fällt vom Vorsaison-Spiegel "
            f"({old_rating_sum}) auf echte Werte ({new_rating_sum}). Erwarteter Saisonstart-Umbruch, "
            f"kein Fehler. Jetzt kicker_derive_player_season.py und die Analyse-Jobs neu laufen lassen."
        )
    elif rating_ratio < MIN_RATING_SUM_RATIO:
        # Saison war schon als live bekannt (kein Spiegel mehr) -- ein
        # Kollaps der Summe ist hier NICHT erwartet, echte Punkte aus
        # bereits gespielten Spieltagen sollten nur steigen oder durch
        # kleine Nachwertungen schwanken.
        result.warnings.append(
            f"{season_id}: Summe rating_sum fällt von {old_rating_sum} auf {new_rating_sum} "
            f"({rating_ratio:.0%} des vorherigen Stands, Schwelle {MIN_RATING_SUM_RATIO:.0%}) -- "
            f"Saison war bereits live, ein Rückgang dieser Größenordnung ist untypisch."
        )
        result.blocking = True

    return result
