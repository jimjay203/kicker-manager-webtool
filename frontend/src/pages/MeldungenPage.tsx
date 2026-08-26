import { useEffect, useState } from "react";
import { api, datum, type Meldung, type Spieler } from "../api";
import { PlayerCombobox } from "../PlayerCombobox";

export function MeldungenPage() {
  const [status, setStatus] = useState<"offen" | "erledigt">("offen");
  const [meldungen, setMeldungen] = useState<Meldung[] | null>(null);
  const [spielerIdEingabe, setSpielerIdEingabe] = useState<Record<number, string>>({});
  const [spieler, setSpieler] = useState<Spieler[]>([]);

  const laden = () => {
    setMeldungen(null);
    api.newsQueue.liste(status).then((d) => setMeldungen(d.meldungen));
  };

  useEffect(laden, [status]);
  // Einmalig laden, für die PlayerCombobox (Namen zu den kicker-IDs) und die
  // "erledigt"-Ansicht (welcher Spieler wurde zugeordnet).
  useEffect(() => {
    api.players.liste(1).then((d) => setSpieler(d.spieler));
  }, []);

  const spielerName = (playerId: string | null) =>
    playerId ? (spieler.find((s) => s.player_id === playerId)?.name ?? playerId) : null;

  const bestaetigen = async (id: number, playerId: string | undefined) => {
    if (!playerId) return;
    await api.newsQueue.bestaetigen(id, playerId);
    laden();
  };

  const ablehnen = async (id: number) => {
    await api.newsQueue.ablehnen(id);
    laden();
  };

  const massenbestaetigen = async () => {
    await api.newsQueue.massenbestaetigen(0.75);
    laden();
  };

  const mitVorschlag = (meldungen ?? []).filter((m) => m.suggested_player_id && (m.confidence ?? 0) >= 0.75);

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
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <span className="card-kicker">Detail</span>
            <h3>Prüfliste</h3>
          </div>
          {status === "offen" && mitVorschlag.length > 0 && (
            <button className="btn" onClick={massenbestaetigen}>
              {mitVorschlag.length} Vorschläge ≥ 75 % übernehmen
            </button>
          )}
        </div>
        {meldungen === null && <p className="empty-state">Lädt …</p>}
        {meldungen !== null && meldungen.length === 0 && (
          <p className="empty-state">
            Keine {status === "offen" ? "offenen" : "erledigten"} Meldungen. Erst
            <code> python3 ligainsider_scraper.py</code> und <code>ligainsider_extract.py</code> laufen lassen, um
            die Prüfliste zu befüllen.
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
                {status === "offen" && <th>Zuordnung</th>}
                {status === "erledigt" && <th>Zugeordneter Spieler</th>}
              </tr>
            </thead>
            <tbody>
              {meldungen.map((m) => (
                <tr key={m.meldung_id}>
                  <td>{m.spieler_name ?? m.player_extern ?? "–"}</td>
                  <td>{m.team_extern ?? "–"}</td>
                  <td>{m.status_code ?? "–"}</td>
                  <td>{m.grund ?? "–"}</td>
                  <td>{datum(m.abgerufen_am)}</td>
                  {status === "offen" && (
                    <td>
                      <div style={{ display: "flex", gap: "var(--space-1)", alignItems: "center" }}>
                        <PlayerCombobox
                          players={spieler}
                          value={spielerIdEingabe[m.meldung_id] ?? m.suggested_player_id ?? null}
                          onChange={(playerId) =>
                            setSpielerIdEingabe((prev) => ({ ...prev, [m.meldung_id]: playerId ?? "" }))
                          }
                        />
                        {m.confidence != null && <span className="tag neutral">{(m.confidence * 100).toFixed(0)} %</span>}
                        <button
                          className="btn-secondary"
                          onClick={() => bestaetigen(m.meldung_id, spielerIdEingabe[m.meldung_id] ?? m.suggested_player_id ?? undefined)}
                        >
                          Bestätigen
                        </button>
                        <button className="btn-ghost" onClick={() => ablehnen(m.meldung_id)}>
                          Ablehnen
                        </button>
                      </div>
                    </td>
                  )}
                  {status === "erledigt" && <td>{spielerName(m.zugeordnet_player_id) ?? "–"}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
