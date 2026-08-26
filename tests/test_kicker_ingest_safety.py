"""Tests für kicker_ingest_safety.

Deckt genau die Unterscheidung ab, für die das Modul gebaut wurde:
- Ein Rückgang der Summenwerte, während der aktuelle Stand noch die
  Vorsaison spiegelt, ist der erwartete Saisonstart-Umbruch -- wird
  geloggt, aber NICHT blockiert.
- Derselbe Rückgang, wenn der aktuelle Stand bereits als "live" gilt
  (kein Spiegel mehr), ist verdächtig -- wird blockiert.
- backup_db() liefert einen wiederherstellbaren, WAL-sicheren Snapshot
  und hält die Aufbewahrungsgrenze ein.

Läuft mit der Standardbibliothek (unittest):
`python3 -m unittest tests/test_kicker_ingest_safety.py -v`
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import kicker_ingest_safety as safety

SCHEMA_SQL = (REPO_ROOT / "schema_kicker.sql").read_text()

LIGA = 1
JAHR_ALT = 2025
JAHR_NEU = 2026
SEASON_ALT = f"se-k{LIGA:04d}{JAHR_ALT:04d}"
SEASON_NEU = f"se-k{LIGA:04d}{JAHR_NEU:04d}"


def _make_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA_SQL)
    return conn


def _insert_player_season(conn, player_id, season_id, rating_sum, matchdays=34):
    conn.execute("INSERT INTO player (player_id) VALUES (?) ON CONFLICT DO NOTHING", (player_id,))
    conn.execute(
        "INSERT INTO season (season_id, liga, jahr, matchdays) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (season_id) DO UPDATE SET matchdays = excluded.matchdays",
        (season_id, LIGA, int(season_id[-4:]), matchdays),
    )
    conn.execute(
        "INSERT INTO player_season (player_id, season_id, rating_sum, source_fetched_at) VALUES (?, ?, ?, ?)",
        (player_id, season_id, rating_sum, "2026-01-01T00:00:00+00:00"),
    )


def _new_payload(players: list[tuple[str, int]], rounds: int = 34) -> dict:
    return {
        "players": [{"id": pid, "ratingBreakDown": {"ratingSum": pts}} for pid, pts in players],
        "rounds": [{}] * rounds,
    }


class MirrorDetectionTest(unittest.TestCase):
    def test_erkennt_vorsaison_spiegel(self):
        conn = _make_memory_db()
        for i in range(10):
            pid = f"pl-{i}"
            _insert_player_season(conn, pid, SEASON_ALT, rating_sum=100 + i)
            _insert_player_season(conn, pid, SEASON_NEU, rating_sum=100 + i)  # identisch = Spiegel
        self.assertTrue(safety._season_is_mirroring_previous_year(conn, SEASON_NEU, LIGA, JAHR_NEU))

    def test_erkennt_kein_spiegel_wenn_werte_abweichen(self):
        conn = _make_memory_db()
        for i in range(10):
            pid = f"pl-{i}"
            _insert_player_season(conn, pid, SEASON_ALT, rating_sum=100 + i)
            _insert_player_season(conn, pid, SEASON_NEU, rating_sum=5 + i)  # klein, echte Live-Werte
        self.assertFalse(safety._season_is_mirroring_previous_year(conn, SEASON_NEU, LIGA, JAHR_NEU))

    def test_erstanlage_ohne_vorherige_zeilen_ist_kein_spiegel(self):
        conn = _make_memory_db()
        self.assertFalse(safety._season_is_mirroring_previous_year(conn, SEASON_NEU, LIGA, JAHR_NEU))


class PlausibilityCheckTest(unittest.TestCase):
    def _setup_mirroring(self, conn, n=10):
        for i in range(n):
            pid = f"pl-{i}"
            _insert_player_season(conn, pid, SEASON_ALT, rating_sum=100 + i)
            _insert_player_season(conn, pid, SEASON_NEU, rating_sum=100 + i)

    def test_erwarteter_umbruch_wird_nicht_blockiert(self):
        """Saison spiegelt noch die Vorsaison -- ein starker Rückgang auf
        kleine, echte Live-Werte ist der erwartete Saisonstart, keine
        Blockade, nur eine Info-Warnung."""
        conn = _make_memory_db()
        self._setup_mirroring(conn)
        new_data = _new_payload([(f"pl-{i}", 3) for i in range(10)])  # z. B. 1 Spieltag gespielt

        result = safety.check_season_plausibility(conn, SEASON_NEU, LIGA, JAHR_NEU, new_data)

        self.assertFalse(result.blocking)
        self.assertTrue(any("ist jetzt live" in w for w in result.warnings))

    def test_unerwarteter_kollaps_wird_blockiert(self):
        """Saison ist bereits als live bekannt (kein Spiegel) -- ein
        Kollaps der Summe ist hier NICHT erwartet und muss blockieren."""
        conn = _make_memory_db()
        for i in range(10):
            pid = f"pl-{i}"
            _insert_player_season(conn, pid, SEASON_ALT, rating_sum=100 + i)
            _insert_player_season(conn, pid, SEASON_NEU, rating_sum=500 + i)  # bereits live, hohe Summe

        new_data = _new_payload([(f"pl-{i}", 3) for i in range(10)])  # plötzlicher Absturz

        result = safety.check_season_plausibility(conn, SEASON_NEU, LIGA, JAHR_NEU, new_data)

        self.assertTrue(result.blocking)
        self.assertTrue(any("untypisch" in w for w in result.warnings))

    def test_normaler_zuwachs_waehrend_laufender_saison_ist_unauffaellig(self):
        conn = _make_memory_db()
        for i in range(10):
            pid = f"pl-{i}"
            _insert_player_season(conn, pid, SEASON_ALT, rating_sum=100 + i)
            _insert_player_season(conn, pid, SEASON_NEU, rating_sum=50 + i)  # schon live, ein paar Spieltage
        new_data = _new_payload([(f"pl-{i}", 55 + i) for i in range(10)])  # steigt weiter, wie erwartet

        result = safety.check_season_plausibility(conn, SEASON_NEU, LIGA, JAHR_NEU, new_data)

        self.assertFalse(result.blocking)

    def test_sinkende_spieltagszahl_blockiert(self):
        conn = _make_memory_db()
        self._setup_mirroring(conn, n=5)
        new_data = _new_payload([(f"pl-{i}", 100 + i) for i in range(5)], rounds=30)  # weniger als die 34 gespeicherten

        result = safety.check_season_plausibility(conn, SEASON_NEU, LIGA, JAHR_NEU, new_data)

        self.assertTrue(result.blocking)

    def test_stark_sinkende_spielerzahl_blockiert(self):
        conn = _make_memory_db()
        self._setup_mirroring(conn, n=10)
        new_data = _new_payload([(f"pl-{i}", 100 + i) for i in range(3)])  # nur noch 3 von 10 Spielern

        result = safety.check_season_plausibility(conn, SEASON_NEU, LIGA, JAHR_NEU, new_data)

        self.assertTrue(result.blocking)

    def test_erstanlage_ohne_vorherige_daten_wird_nie_blockiert(self):
        conn = _make_memory_db()
        conn.execute(
            "INSERT INTO season (season_id, liga, jahr, matchdays) VALUES (?, ?, ?, ?)",
            (SEASON_NEU, LIGA, JAHR_NEU, 34),
        )
        new_data = _new_payload([("pl-0", 100)])

        result = safety.check_season_plausibility(conn, SEASON_NEU, LIGA, JAHR_NEU, new_data)

        self.assertFalse(result.blocking)
        self.assertEqual(result.warnings, [])


class BackupTest(unittest.TestCase):
    def test_kein_backup_wenn_datei_noch_nicht_existiert(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "kicker.db"
            result = safety.backup_db(missing, Path(tmp) / "backups")
            self.assertIsNone(result)

    def test_backup_erzeugt_wiederherstellbaren_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "kicker.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(SCHEMA_SQL)
            conn.execute("INSERT INTO player (player_id) VALUES ('pl-0')")
            conn.commit()
            conn.close()

            backup_path = safety.backup_db(db_path, Path(tmp) / "backups")

            self.assertIsNotNone(backup_path)
            self.assertTrue(backup_path.exists())
            restored = sqlite3.connect(backup_path)
            row = restored.execute("SELECT player_id FROM player").fetchone()
            self.assertEqual(row[0], "pl-0")
            restored.close()

    def test_aufbewahrungsgrenze_wird_eingehalten(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "kicker.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(SCHEMA_SQL)
            conn.close()
            backup_dir = Path(tmp) / "backups"

            for _ in range(5):
                safety.backup_db(db_path, backup_dir, keep=3)

            remaining = sorted(backup_dir.glob("kicker_*.db"))
            self.assertLessEqual(len(remaining), 3)


if __name__ == "__main__":
    unittest.main()
