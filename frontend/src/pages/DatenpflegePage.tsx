import { useEffect, useState } from "react";
import { api, datum, type IngestStatus, type Modellguete, type Regelpruefung } from "../api";

export function DatenpflegePage() {
  const [status, setStatus] = useState<IngestStatus | null>(null);
  const [regel, setRegel] = useState<Regelpruefung | null>(null);
  const [modell, setModell] = useState<Modellguete | null>(null);
  const [error, setError] = useState<string | null>(null);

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

  const trigger = async (quelle: string) => {
    const res = await api.ingestStatus.trigger(quelle);
    setStatus((prev) => (prev ? { ...prev, aktueller_lauf: res as IngestStatus["aktueller_lauf"] } : prev));
  };

  return (
    <div>
      {error && <p className="error-state">Fehler: {error}</p>}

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
                <th></th>
              </tr>
            </thead>
            <tbody>
              {status.quellen.map((q) => (
                <tr key={q.quelle}>
                  <td>{q.quelle}</td>
                  <td>{datum(q.letzter_abruf)}</td>
                  <td className="num">{q.n_abrufe}</td>
                  <td>
                    <button className="btn-secondary" onClick={() => trigger(q.quelle)}>
                      Jetzt abrufen
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {status?.aktueller_lauf.status && (
        <div className="card" style={{ marginBottom: "var(--space-4)" }}>
          <span className="card-kicker">Letzter Trigger</span>
          <h3>{status.aktueller_lauf.quelle}</h3>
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
