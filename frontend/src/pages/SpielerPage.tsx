import { useEffect, useState } from "react";
import { api, eur, pct, POSITION_LABEL, type AnnotationTyp, type Spieler, type SpielerDetail } from "../api";
import { Icon } from "../Icon";

export function SpielerPage() {
  const [liga, setLiga] = useState(1);
  const [spieler, setSpieler] = useState<Spieler[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    setSpieler(null);
    setError(null);
    api.players
      .liste(liga)
      .then((d) => setSpieler(d.spieler))
      .catch((e) => setError(e.message));
  }, [liga]);

  return (
    <div>
      <div className="chip-row" style={{ display: "flex", gap: "var(--space-2)", marginBottom: "var(--space-4)" }}>
        {[1, 2, 3].map((l) => (
          <button key={l} className="chip" aria-pressed={liga === l} onClick={() => setLiga(l)}>
            Liga {l}
          </button>
        ))}
      </div>

      <div className="card">
        <span className="card-kicker">Detail</span>
        <h3>Spielertabelle</h3>
        {error && <p className="error-state">Fehler: {error}</p>}
        {!error && spieler === null && <p className="empty-state">Lädt …</p>}
        {spieler !== null && spieler.length === 0 && (
          <p className="empty-state">Keine Spieler für Liga {liga} / Saison 2026 gefunden.</p>
        )}
        {spieler !== null && spieler.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Verein</th>
                <th>Position</th>
                <th className="num">Marktwert</th>
                <th className="num">Punkte/Mio.</th>
                <th className="num">Startelf-Quote</th>
              </tr>
            </thead>
            <tbody>
              {spieler.slice(0, 100).map((s) => (
                <tr key={s.player_id} onClick={() => setSelected(s.player_id)} style={{ cursor: "pointer" }}>
                  <td>{s.name ?? "–"}</td>
                  <td>{s.team_name ?? "–"}</td>
                  <td>{s.position ? POSITION_LABEL[s.position] : "–"}</td>
                  <td className="num">{eur(s.market_value)}</td>
                  <td className="num">{s.punkte_pro_million != null ? s.punkte_pro_million.toFixed(1) : "–"}</td>
                  <td className="num">{pct(s.startelf_quote)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {spieler !== null && spieler.length > 100 && (
          <p className="footnote">{spieler.length - 100} weitere Spieler nicht angezeigt (Grundgerüst, kein „Mehr laden" implementiert).</p>
        )}
      </div>

      {selected && <SpielerDrawer playerId={selected} liga={liga} onClose={() => setSelected(null)} />}
    </div>
  );
}

function SpielerDrawer({ playerId, liga, onClose }: { playerId: string; liga: number; onClose: () => void }) {
  const [detail, setDetail] = useState<SpielerDetail | null>(null);
  const [typen, setTypen] = useState<AnnotationTyp[]>([]);
  const [schluessel, setSchluessel] = useState("kapitaen");
  const [wert, setWert] = useState("true");
  const [status, setStatus] = useState<string | null>(null);

  const laden = () => {
    api.players.detail(playerId, liga).then(setDetail);
  };

  useEffect(() => {
    laden();
    api.annotations.typen().then((d) => setTypen(d.typen.filter((t) => t.entity_typ === "player")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playerId, liga]);

  const speichern = async () => {
    setStatus("speichert …");
    try {
      await api.annotations.speichern({ entity_typ: "player", entity_id: playerId, schluessel, wert, quelle: "webtool" });
      setStatus("gespeichert");
      laden();
    } catch (e) {
      setStatus(`Fehler: ${(e as Error).message}`);
    }
  };

  return (
    <div className="card" style={{ marginTop: "var(--space-4)" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h3>{detail?.name ?? playerId}</h3>
        <button className="btn-ghost" onClick={onClose} aria-label="Schließen">
          <Icon name="close" />
        </button>
      </div>
      {!detail && <p className="empty-state">Lädt …</p>}
      {detail && (
        <>
          <p className="footnote">
            {detail.team_name} · {detail.position ? POSITION_LABEL[detail.position] : "–"} ·{" "}
            {detail.herkunft === "abgeleitet" ? "Vorsaison rekonstruiert" : "Vorsaison aus Quelle"}
          </p>
          <table>
            <thead>
              <tr>
                <th>Jahr</th>
                <th className="num">Punkte</th>
                <th className="num">Marktwert</th>
              </tr>
            </thead>
            <tbody>
              {detail.punkte_historie.map((h) => (
                <tr key={h.jahr}>
                  <td>{h.jahr}</td>
                  <td className="num">{h.rating_sum ?? "–"}</td>
                  <td className="num">{eur(h.market_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3 style={{ marginTop: "var(--space-5)" }}>Annotation setzen</h3>
          <div style={{ display: "flex", gap: "var(--space-2)", alignItems: "center", marginTop: "var(--space-2)" }}>
            <select value={schluessel} onChange={(e) => setSchluessel(e.target.value)}>
              {typen.map((t) => (
                <option key={t.schluessel} value={t.schluessel}>
                  {t.beschreibung ?? t.schluessel}
                </option>
              ))}
            </select>
            <input value={wert} onChange={(e) => setWert(e.target.value)} placeholder="Wert" />
            <button className="btn" onClick={speichern}>
              Speichern
            </button>
          </div>
          {status && <p className="footnote">{status}</p>}

          {detail.annotationen.length > 0 && (
            <table style={{ marginTop: "var(--space-3)" }}>
              <thead>
                <tr>
                  <th>Schlüssel</th>
                  <th>Wert</th>
                  <th>Gültig ab</th>
                </tr>
              </thead>
              <tbody>
                {detail.annotationen.map((a) => (
                  <tr key={a.id}>
                    <td>{a.schluessel}</td>
                    <td>{a.wert ?? "–"}</td>
                    <td>{new Date(a.gueltig_ab).toLocaleDateString("de-DE")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}
