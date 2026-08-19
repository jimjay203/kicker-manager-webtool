import { useEffect, useState } from "react";
import { api, datum, type IngestStatus } from "../api";

export function DatenpflegePage() {
  const [status, setStatus] = useState<IngestStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const laden = () => {
    api.ingestStatus
      .status()
      .then(setStatus)
      .catch((e) => setError(e.message));
  };

  useEffect(laden, []);

  const trigger = async (quelle: string) => {
    const res = await api.ingestStatus.trigger(quelle);
    setStatus((prev) => (prev ? { ...prev, aktueller_lauf: res as IngestStatus["aktueller_lauf"] } : prev));
  };

  return (
    <div>
      <div className="card">
        <span className="card-kicker">Zustand</span>
        <h3>Letzter Abruf je Quelle</h3>
        {error && <p className="error-state">Fehler: {error}</p>}
        {!error && status === null && <p className="empty-state">Lädt …</p>}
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
        <div className="card" style={{ marginTop: "var(--space-4)" }}>
          <span className="card-kicker">Letzter Trigger</span>
          <h3>{status.aktueller_lauf.quelle}</h3>
          <p>{status.aktueller_lauf.meldung}</p>
          <p className="footnote">Gestartet: {datum(status.aktueller_lauf.gestartet_am)}</p>
        </div>
      )}
    </div>
  );
}
