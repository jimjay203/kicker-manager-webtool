import { useEffect, useRef, useState } from "react";
import { api, datum, type IngestStatus, type Modellguete, type Regelpruefung } from "../api";

const AKTIONEN: { quelle: string; label: string }[] = [
  { quelle: "kicker", label: "kicker aktualisieren" },
  { quelle: "ligainsider_sammeln", label: "LigaInsider sammeln" },
  { quelle: "ligainsider_extrahieren", label: "LigaInsider extrahieren" },
  { quelle: "ligainsider_ranking", label: "LigaInsider-Ranking aktualisieren" },
];

export function DatenpflegePage() {
  const [status, setStatus] = useState<IngestStatus | null>(null);
  const [regel, setRegel] = useState<Regelpruefung | null>(null);
  const [modell, setModell] = useState<Modellguete | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const laden = () => {
    api.ingestStatus
      .status()
      .then(setStatus)
      .catch((e) => setError(e.message));
  };

  useEffect(() => {
    laden();
    api.ingestStatus.regelpruefung().then(setRegel).catch((e) => setError(e.message));
    api.ingestStatus.modellguete().then(setModell).catch((e) => setError(e.message));
  }, []);

  // Solange ein Lauf "läuft", alle 3s erneut abfragen, damit der Nutzer
  // nicht manuell neu laden muss, um das Ende eines ~40s-Laufs zu sehen.
  useEffect(() => {
    const laeuft = status?.aktueller_lauf.status === "läuft";
    if (laeuft && pollRef.current === null) {
      pollRef.current = setInterval(laden, 3000);
    } else if (!laeuft && pollRef.current !== null) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    return () => {
      if (pollRef.current !== null) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [status?.aktueller_lauf.status]);

  const laeuft = status?.aktueller_lauf.status === "läuft";

  const trigger = async (quelle: string) => {
    setError(null);
    try {
      const res = await api.ingestStatus.trigger(quelle);
      setStatus((prev) => (prev ? { ...prev, aktueller_lauf: res as IngestStatus["aktueller_lauf"] } : prev));
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div>
      {error && <p className="error-state">Fehler: {error}</p>}

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Aktion</span>
        <h3>Aktualisieren</h3>
        <p className="footnote">
          Vor jedem Lauf wird die betroffene Datenbank gesichert (data/backups/); bei kicker prüft eine
          Plausibilitätsprüfung, ob ein Rückgang der Werte der erwartete Saisonstart-Umbruch ist oder ein
          fehlerhafter Abruf — im Zweifel wird nichts geschrieben. LigaInsider-Ranking (22 Kategorien, Saisons ab
          2020) dauert wegen der vielen Einzelabrufe rund 5 Minuten.
        </p>
        <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
          {AKTIONEN.map((a) => (
            <button key={a.quelle} className="btn-secondary" disabled={laeuft} onClick={() => trigger(a.quelle)}>
              {a.label}
            </button>
          ))}
        </div>
      </div>

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Zustand</span>
        <h3>Letzter Abruf je Quelle</h3>
        {status === null && <p className="empty-state">Lädt …</p>}
        {status && (
          <table>
            <thead>
              <tr>
                <th>Quelle</th>
                <th>Letzter Abruf</th>
                <th className="num">Anzahl Abrufe</th>
              </tr>
            </thead>
            <tbody>
              {status.quellen.map((q) => (
                <tr key={q.quelle}>
                  <td>{q.quelle}</td>
                  <td>{datum(q.letzter_abruf)}</td>
                  <td className="num">{q.n_abrufe}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {status?.aktueller_lauf.status && (
        <div className="card" style={{ marginBottom: "var(--space-4)" }}>
          <span className="card-kicker">Letzter Trigger</span>
          <h3>
            {status.aktueller_lauf.quelle} — {status.aktueller_lauf.status}
          </h3>
          <p>{status.aktueller_lauf.meldung}</p>
          <p className="footnote">Gestartet: {datum(status.aktueller_lauf.gestartet_am)}</p>
        </div>
      )}

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Detail</span>
        <h3>Regelprüfung</h3>
        <p className="footnote">
          Konstanten je Saison und Liga — die historisch belegten Brüche (Startelf 2→4 ab 2021/22, Assist 1→2 ab
          2024/25) sind erwartet, keine Verstöße.
        </p>
        {regel === null && <p className="empty-state">Lädt …</p>}
        {regel && (
          <table>
            <thead>
              <tr>
                <th>Liga</th>
                <th>Saison</th>
                <th className="num">Startelf-Bonus</th>
                <th className="num">Assist-Bonus</th>
              </tr>
            </thead>
            <tbody>
              {regel.konstanten_je_saison.map((r, i) => (
                <tr key={i}>
                  <td>{r.liga}</td>
                  <td>
                    {r.jahr}/{(r.jahr + 1) % 100}
                  </td>
                  <td className="num">{r.starter_bonus}</td>
                  <td className="num">{r.assist_bonus}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <span className="card-kicker">Deutung</span>
        <h3>Modellgüte</h3>
        <p className="footnote">
          R² und Trainingszeitpunkt je Modell — niedriges R² heißt: Residuen als Screening lesen, nicht als
          Bewertung.
        </p>
        {modell === null && <p className="empty-state">Lädt …</p>}
        {modell && (
          <div className="grid">
            <div style={{ gridColumn: "span 6" }}>
              <h3 style={{ marginBottom: "var(--space-2)" }}>Preismodell</h3>
              {modell.preismodell.length === 0 && <p className="footnote">Noch nicht berechnet.</p>}
              {modell.preismodell.map((m, i) => (
                <p key={i} className="footnote">
                  {m.season_id}: R² {m.model_r2?.toFixed(2)}, n={m.n}, berechnet {new Date(m.computed_at).toLocaleString("de-DE")}
                </p>
              ))}
            </div>
            <div style={{ gridColumn: "span 6" }}>
              <h3 style={{ marginBottom: "var(--space-2)" }}>Punktemodell</h3>
              {modell.punktemodell.length === 0 && <p className="footnote">Noch nicht berechnet.</p>}
              {modell.punktemodell.map((m, i) => (
                <p key={i} className="footnote">
                  {m.season_id}: R² {m.model_r2?.toFixed(2)}, n={m.n}, berechnet {new Date(m.computed_at).toLocaleString("de-DE")}
                </p>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
