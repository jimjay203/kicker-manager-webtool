import { useEffect, useState } from "react";
import {
  api, eur, POSITION_LABEL,
  type SimulationErgebnis, type SolverVorschlag, type SzenarioDetail, type SzenarioKurz,
} from "../api";
import { useAktiverEntwurf } from "../aktiverEntwurf";
import { Histogram } from "../charts/BarChart";

// Werkzeug ist bewusst auf Liga 1 (Bundesliga) eingeschränkt -- nur die
// Bundesliga wird tatsächlich gespielt, siehe README.md.
const LIGA = 1;

export function KaderPage() {
  const { aktiv, setAktiv } = useAktiverEntwurf();
  const [szenarien, setSzenarien] = useState<SzenarioKurz[]>([]);
  const [detail, setDetail] = useState<SzenarioDetail | null>(null);
  const [neuerName, setNeuerName] = useState("");
  const [spielerIdEingabe, setSpielerIdEingabe] = useState("");
  const [vorschlaege, setVorschlaege] = useState<SolverVorschlag[] | null>(null);
  const [solveFehler, setSolveFehler] = useState<string | null>(null);
  const [solveLaeuft, setSolveLaeuft] = useState(false);
  const [simulation, setSimulation] = useState<SimulationErgebnis | null>(null);
  const [simFehler, setSimFehler] = useState<string | null>(null);
  const [simLaeuft, setSimLaeuft] = useState(false);

  const szenarienLaden = () => {
    api.squad.szenarien(LIGA).then((d) => {
      setSzenarien(d.szenarien);
      if (!aktiv && d.szenarien.length > 0) setAktiv({ id: d.szenarien[0].id, name: d.szenarien[0].name });
    });
  };

  useEffect(() => {
    szenarienLaden();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (aktiv) api.squad.detail(aktiv.id).then(setDetail);
    else setDetail(null);
    setVorschlaege(null);
    setSimulation(null);
  }, [aktiv]);

  const anlegen = async () => {
    if (!neuerName) return;
    const res = await api.squad.anlegen(neuerName, LIGA);
    const name = neuerName;
    setNeuerName("");
    szenarienLaden();
    setAktiv({ id: res.id, name });
  };

  const hinzufuegen = async () => {
    if (!aktiv || !spielerIdEingabe) return;
    await api.squad.spielerHinzufuegen(aktiv.id, spielerIdEingabe);
    setSpielerIdEingabe("");
    api.squad.detail(aktiv.id).then(setDetail);
    szenarienLaden();
  };

  const entfernen = async (playerId: string) => {
    if (!aktiv) return;
    await api.squad.spielerEntfernen(aktiv.id, playerId);
    api.squad.detail(aktiv.id).then(setDetail);
    szenarienLaden();
  };

  const solverVorschlagAnfordern = async () => {
    if (!aktiv) return;
    setSolveLaeuft(true);
    setSolveFehler(null);
    try {
      const res = await api.squad.solve(aktiv.id, 3);
      setVorschlaege(res.vorschlaege);
    } catch (e) {
      setSolveFehler((e as Error).message);
    } finally {
      setSolveLaeuft(false);
    }
  };

  const vorschlagUebernehmen = async (v: SolverVorschlag) => {
    if (!aktiv) return;
    await api.squad.uebernehmen(aktiv.id, v.spieler.map((s) => s.player_id));
    setVorschlaege(null);
    api.squad.detail(aktiv.id).then(setDetail);
    szenarienLaden();
  };

  const simulieren = async () => {
    if (!aktiv) return;
    setSimLaeuft(true);
    setSimFehler(null);
    try {
      const res = await api.squad.simulieren(aktiv.id, 3000);
      setSimulation(res);
    } catch (e) {
      setSimFehler((e as Error).message);
    } finally {
      setSimLaeuft(false);
    }
  };

  return (
    <div>
      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Zustand</span>
        <h3>Kaderentwürfe</h3>
        {szenarien.length === 0 && <p className="empty-state">Noch kein Kaderentwurf.</p>}
        <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap", marginTop: "var(--space-2)" }}>
          {szenarien.map((sz) => (
            <button
              key={sz.id}
              className="chip"
              aria-pressed={aktiv?.id === sz.id}
              onClick={() => setAktiv({ id: sz.id, name: sz.name })}
            >
              {sz.name} ({sz.n_spieler})
            </button>
          ))}
        </div>
        <div style={{ display: "flex", gap: "var(--space-2)", marginTop: "var(--space-3)" }}>
          <input value={neuerName} onChange={(e) => setNeuerName(e.target.value)} placeholder="Name des neuen Entwurfs" />
          <button className="btn" onClick={anlegen}>
            Entwurf anlegen
          </button>
        </div>
      </div>

      {detail && (
        <div className="card" style={{ marginBottom: "var(--space-4)" }}>
          <span className="card-kicker">Detail</span>
          <h3>{detail.name}</h3>
          <div className="grid" style={{ marginTop: "var(--space-3)" }}>
            <div className="card" style={{ gridColumn: "span 3" }}>
              <span className="card-kicker">Budget</span>
              <div className="value-hero">{eur(detail.restbudget)}</div>
              <p className="footnote">von {eur(detail.budget)}</p>
            </div>
            {(Object.keys(detail.quoten) as (keyof typeof detail.quoten)[]).map((pos) => (
              <div className="card" key={pos} style={{ gridColumn: "span 2" }}>
                <span className="card-kicker">{POSITION_LABEL[pos]}</span>
                <div className="value-hero">
                  {detail.belegt[pos]}
                  <span className="unit">/ {detail.quoten[pos]}</span>
                </div>
              </div>
            ))}
          </div>

          <div style={{ display: "flex", gap: "var(--space-2)", marginTop: "var(--space-4)" }}>
            <input
              value={spielerIdEingabe}
              onChange={(e) => setSpielerIdEingabe(e.target.value)}
              placeholder="Spieler-ID (pl-k...), oder auf der Spieler-Seite direkt hinzufügen"
              style={{ flex: 1 }}
            />
            <button className="btn" onClick={hinzufuegen}>
              Hinzufügen
            </button>
          </div>

          {detail.spieler.length === 0 ? (
            <p className="empty-state">Noch keine Spieler im Entwurf.</p>
          ) : (
            <table style={{ marginTop: "var(--space-3)" }}>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Verein</th>
                  <th>Position</th>
                  <th className="num">Marktwert</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {detail.spieler.map((s) => (
                  <tr key={s.player_id}>
                    <td>{s.name ?? s.player_id}</td>
                    <td>{s.team_name ?? "–"}</td>
                    <td>{s.position ? POSITION_LABEL[s.position] : "–"}</td>
                    <td className="num">{eur(s.market_value)}</td>
                    <td>
                      <button className="btn-ghost" onClick={() => entfernen(s.player_id)}>
                        Entfernen
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {aktiv && (
        <div className="card" style={{ marginBottom: "var(--space-4)" }}>
          <span className="card-kicker">Deutung — unbestätigt</span>
          <h3>Solver-Vorschlag</h3>
          <p className="footnote">
            Füllt die freien Plätze punktemaximal unter Budget/Quoten -- committet nichts, bis ein Vorschlag
            übernommen wird. Bereits im Entwurf befindliche Spieler bleiben fixiert.
          </p>
          <button className="btn" onClick={solverVorschlagAnfordern} disabled={solveLaeuft}>
            {solveLaeuft ? "Rechnet …" : "Vorschlag berechnen"}
          </button>
          {solveFehler && <p className="error-state">Fehler: {solveFehler}</p>}
          {vorschlaege && vorschlaege.length === 0 && <p className="empty-state">Keine zulässige Lösung gefunden.</p>}
          {vorschlaege?.map((v, i) => (
            <div key={i} className="card" style={{ marginTop: "var(--space-3)" }}>
              <span className="card-kicker">Alternative {i + 1}</span>
              <p>
                {v.total_points.toFixed(0)} Prognosepunkte gesamt · {eur(v.total_cost)}
              </p>
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Verein</th>
                    <th>Position</th>
                    <th className="num">Marktwert</th>
                    <th className="num">Prognose</th>
                  </tr>
                </thead>
                <tbody>
                  {v.spieler.map((s) => (
                    <tr key={s.player_id}>
                      <td>{s.name ?? s.player_id}</td>
                      <td>{s.verein_2026 ?? "–"}</td>
                      <td>{s.position_2026 ? POSITION_LABEL[s.position_2026] : "–"}</td>
                      <td className="num">{eur(s.market_value_2026)}</td>
                      <td className="num">{s.predicted_points_2026 != null ? s.predicted_points_2026.toFixed(0) : "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <button className="btn" style={{ marginTop: "var(--space-2)" }} onClick={() => vorschlagUebernehmen(v)}>
                Diesen Vorschlag übernehmen
              </button>
            </div>
          ))}
        </div>
      )}

      {aktiv && (
        <div className="card">
          <span className="card-kicker">Deutung</span>
          <h3>Simulation</h3>
          <p className="footnote">
            Bootstrap aus den echten Punkte-je-Spiel-Historien der 22 Kaderspieler, je simulierter Saison die
            beste zulässige Elf pro Spieltag (nicht die Kadersumme). Zielgröße ist der Median, nicht der
            Mittelwert (Robustheit vor Erwartungswert).
          </p>
          <button className="btn" onClick={simulieren} disabled={simLaeuft}>
            {simLaeuft ? "Simuliert …" : "3.000 Saisons simulieren"}
          </button>
          {simFehler && <p className="error-state">Fehler: {simFehler}</p>}
          {simulation && (
            <>
              <div className="grid" style={{ marginTop: "var(--space-3)" }}>
                <div className="card" style={{ gridColumn: "span 3" }}>
                  <span className="card-kicker">Median</span>
                  <div className="value-hero">{simulation.zusammenfassung.median.toFixed(0)}</div>
                </div>
                <div className="card" style={{ gridColumn: "span 3" }}>
                  <span className="card-kicker">Q25</span>
                  <div className="value-hero">{simulation.zusammenfassung.q25.toFixed(0)}</div>
                </div>
                <div className="card" style={{ gridColumn: "span 3" }}>
                  <span className="card-kicker">10. Perzentil</span>
                  <div className="value-hero">{simulation.zusammenfassung.q10.toFixed(0)}</div>
                </div>
                <div className="card" style={{ gridColumn: "span 3" }}>
                  <span className="card-kicker">Mittelwert</span>
                  <div className="value-hero">{simulation.zusammenfassung.mean.toFixed(0)}</div>
                </div>
              </div>
              <div style={{ height: 280, marginTop: "var(--space-4)" }}>
                <Histogram values={simulation.verteilung} />
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
