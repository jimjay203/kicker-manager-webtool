import { useEffect, useState } from "react";
import { api, eur, POSITION_LABEL, type SzenarioDetail, type SzenarioKurz } from "../api";

export function KaderPage() {
  const [liga, setLiga] = useState(1);
  const [szenarien, setSzenarien] = useState<SzenarioKurz[]>([]);
  const [aktivId, setAktivId] = useState<number | null>(null);
  const [detail, setDetail] = useState<SzenarioDetail | null>(null);
  const [neuerName, setNeuerName] = useState("");
  const [spielerIdEingabe, setSpielerIdEingabe] = useState("");

  const szenarienLaden = () => {
    api.squad.szenarien(liga).then((d) => {
      setSzenarien(d.szenarien);
      if (!aktivId && d.szenarien.length > 0) setAktivId(d.szenarien[0].id);
    });
  };

  useEffect(() => {
    setDetail(null);
    setAktivId(null);
    szenarienLaden();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liga]);

  useEffect(() => {
    if (aktivId != null) api.squad.detail(aktivId).then(setDetail);
  }, [aktivId]);

  const anlegen = async () => {
    if (!neuerName) return;
    const res = await api.squad.anlegen(neuerName, liga);
    setNeuerName("");
    szenarienLaden();
    setAktivId(res.id);
  };

  const hinzufuegen = async () => {
    if (!aktivId || !spielerIdEingabe) return;
    await api.squad.spielerHinzufuegen(aktivId, spielerIdEingabe);
    setSpielerIdEingabe("");
    api.squad.detail(aktivId).then(setDetail);
  };

  const entfernen = async (playerId: string) => {
    if (!aktivId) return;
    await api.squad.spielerEntfernen(aktivId, playerId);
    api.squad.detail(aktivId).then(setDetail);
  };

  return (
    <div>
      <div style={{ display: "flex", gap: "var(--space-2)", marginBottom: "var(--space-4)" }}>
        {[1, 2, 3].map((l) => (
          <button key={l} className="chip" aria-pressed={liga === l} onClick={() => setLiga(l)}>
            Liga {l}
          </button>
        ))}
      </div>

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Zustand</span>
        <h3>Kaderentwürfe</h3>
        {szenarien.length === 0 && <p className="empty-state">Noch kein Kaderentwurf für Liga {liga}.</p>}
        <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap", marginTop: "var(--space-2)" }}>
          {szenarien.map((sz) => (
            <button key={sz.id} className="chip" aria-pressed={aktivId === sz.id} onClick={() => setAktivId(sz.id)}>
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
        <div className="card">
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
              placeholder="Spieler-ID (pl-k...), siehe Seite Spieler"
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
    </div>
  );
}
