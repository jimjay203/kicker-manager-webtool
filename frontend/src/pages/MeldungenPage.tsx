import { useEffect, useState } from "react";
import { api, datum, type Meldung } from "../api";

export function MeldungenPage() {
  const [status, setStatus] = useState<"offen" | "erledigt">("offen");
  const [meldungen, setMeldungen] = useState<Meldung[] | null>(null);
  const [spielerIdEingabe, setSpielerIdEingabe] = useState<Record<number, string>>({});

  const laden = () => {
    setMeldungen(null);
    api.newsQueue.liste(status).then((d) => setMeldungen(d.meldungen));
  };

  useEffect(laden, [status]);

  const bestaetigen = async (id: number) => {
    const playerId = spielerIdEingabe[id];
    if (!playerId) return;
    await api.newsQueue.bestaetigen(id, playerId);
    laden();
  };

  const ablehnen = async (id: number) => {
    await api.newsQueue.ablehnen(id);
    laden();
  };

  return (
    <div>
      <div style={{ display: "flex", gap: "var(--space-2)", marginBottom: "var(--space-4)" }}>
        <button className="chip" aria-pressed={status === "offen"} onClick={() => setStatus("offen")}>
          offen
        </button>
        <button className="chip" aria-pressed={status === "erledigt"} onClick={() => setStatus("erledigt")}>
          erledigt
        </button>
      </div>

      <div className="card">
        <span className="card-kicker">Detail</span>
        <h3>Prüfliste</h3>
        {meldungen === null && <p className="empty-state">Lädt …</p>}
        {meldungen !== null && meldungen.length === 0 && (
          <p className="empty-state">
            Keine {status === "offen" ? "offenen" : "erledigten"} Meldungen. Der LigaInsider-Scraper, der diese
            Tabelle befüllt, ist nicht Teil dieses Auftrags (siehe README.md) -- die Liste bleibt bis dahin leer.
          </p>
        )}
        {meldungen !== null && meldungen.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Spieler</th>
                <th>Verein</th>
                <th>Status</th>
                <th>Grund</th>
                <th>Abgerufen</th>
                {status === "offen" && <th>Zuordnen</th>}
              </tr>
            </thead>
            <tbody>
              {meldungen.map((m) => (
                <tr key={m.id}>
                  <td>{m.spieler_name ?? m.player_extern ?? "–"}</td>
                  <td>{m.team_extern ?? "–"}</td>
                  <td>{m.status_code ?? "–"}</td>
                  <td>{m.grund ?? "–"}</td>
                  <td>{datum(m.abgerufen_am)}</td>
                  {status === "offen" && (
                    <td>
                      <div style={{ display: "flex", gap: "var(--space-1)" }}>
                        <input
                          placeholder="pl-k..."
                          value={spielerIdEingabe[m.id] ?? ""}
                          onChange={(e) => setSpielerIdEingabe((prev) => ({ ...prev, [m.id]: e.target.value }))}
                          style={{ width: 110 }}
                        />
                        <button className="btn-secondary" onClick={() => bestaetigen(m.id)}>
                          Bestätigen
                        </button>
                        <button className="btn-ghost" onClick={() => ablehnen(m.id)}>
                          Ablehnen
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
