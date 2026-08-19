import { useEffect, useState } from "react";
import { api, type Verein } from "../api";
import { HorizontalBarChart } from "../charts/BarChart";

export function VereinePage() {
  const [vereine, setVereine] = useState<Verein[] | null>(null);
  const [hinweis, setHinweis] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.vereine
      .liste(1)
      .then((d) => {
        setVereine(d.vereine);
        setHinweis(d.hinweis ?? null);
      })
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div>
      {error && <p className="error-state">Fehler: {error}</p>}

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Verlauf</span>
        <h3>xpts-Differenz je Verein</h3>
        {vereine === null && <p className="empty-state">Lädt …</p>}
        {vereine !== null && vereine.length === 0 && <p className="empty-state">{hinweis ?? "Keine Vereinsdaten."}</p>}
        {vereine !== null && vereine.length > 0 && (
          <div style={{ height: 400 }}>
            <HorizontalBarChart labels={vereine.map((v) => v.name)} values={vereine.map((v) => v.xpts_differenz)} signed />
          </div>
        )}
      </div>

      {vereine !== null && vereine.length > 0 && (
        <div className="card">
          <span className="card-kicker">Detail</span>
          <h3>Vereinstabelle</h3>
          <table>
            <thead>
              <tr>
                <th>Verein</th>
                <th className="num">Weiße-Weste-Quote</th>
                <th className="num">Tore</th>
                <th className="num">xGA</th>
                <th className="num">xpts-Differenz</th>
                <th>Kapitän</th>
              </tr>
            </thead>
            <tbody>
              {vereine.map((v) => (
                <tr key={v.team_id}>
                  <td>{v.name}</td>
                  <td className="num">{(v.weisse_westen_quote * 100).toFixed(0)} %</td>
                  <td className="num">{v.tore}</td>
                  <td className="num">{v.xga_schnitt.toFixed(2)}</td>
                  <td className="num">
                    {v.xpts_differenz >= 0 ? "+" : ""}
                    {v.xpts_differenz.toFixed(1)}
                  </td>
                  <td>{v.annotationen.kapitaen ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
