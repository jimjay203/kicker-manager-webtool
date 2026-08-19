import { useEffect, useState } from "react";
import { api, eur, pct, POSITION_LABEL, type AnnotationTyp, type Spieler, type SpielerDetail, type SpielerKennzahlen } from "../api";
import { Icon } from "../Icon";
import { useAktiverEntwurf } from "../aktiverEntwurf";

// Werkzeug ist bewusst auf Liga 1 (Bundesliga) eingeschränkt -- nur die
// Bundesliga wird tatsächlich gespielt, siehe README.md.
const LIGA = 1;

export function SpielerPage() {
  const [spieler, setSpieler] = useState<Spieler[] | null>(null);
  const [kennzahlen, setKennzahlen] = useState<SpielerKennzahlen | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);
  const { aktiv } = useAktiverEntwurf();

  useEffect(() => {
    api.players
      .liste(LIGA)
      .then((d) => setSpieler(d.spieler))
      .catch((e) => setError(e.message));
    api.players.kennzahlen(LIGA).then(setKennzahlen);
  }, []);

  const zumEntwurfHinzufuegen = async (s: Spieler, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!aktiv) {
      setMeldung("Erst einen Kaderentwurf auf der Seite Kader anlegen oder auswählen.");
      return;
    }
    try {
      await api.squad.spielerHinzufuegen(aktiv.id, s.player_id);
      setMeldung(`${s.name ?? s.player_id} → ${aktiv.name}`);
    } catch (err) {
      setMeldung(`Fehler: ${(err as Error).message}`);
    }
  };

  const rekonstruiert = (spieler ?? []).filter((s) => s.vorsaison_herkunft === "abgeleitet");
  const rekonstruiertStand = rekonstruiert.reduce<string | null>((latest, s) => {
    const t = s.vorsaison_source_fetched_at;
    return t && (!latest || t > latest) ? t : latest;
  }, null);

  return (
    <div>
      {meldung && (
        <div className="card" style={{ marginBottom: "var(--space-3)", display: "flex", justifyContent: "space-between" }}>
          <span>{meldung}</span>
          <button className="btn-ghost" onClick={() => setMeldung(null)} aria-label="Schließen">
            <Icon name="close" />
          </button>
        </div>
      )}

      <div className="grid" style={{ marginBottom: "var(--space-4)" }}>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Kandidaten</h3>
          <div className="value-hero">{kennzahlen?.kandidaten ?? "–"}</div>
        </div>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Median-Residuum</h3>
          <div className="value-hero">{pct(kennzahlen?.median_residuum ?? null)}</div>
        </div>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Unterbewertet</h3>
          <div className="value-hero">
            {kennzahlen?.unterbewertet ?? "–"}
            <span className="unit">≤ −20 %</span>
          </div>
        </div>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Ø Prognosepunkte</h3>
          <div className="value-hero">{kennzahlen?.avg_prognosepunkte != null ? kennzahlen.avg_prognosepunkte.toFixed(0) : "–"}</div>
        </div>
      </div>

      <div className="card">
        <span className="card-kicker">Detail</span>
        <h3>Spielertabelle</h3>
        {error && <p className="error-state">Fehler: {error}</p>}
        {!error && spieler === null && <p className="empty-state">Lädt …</p>}
        {spieler !== null && spieler.length === 0 && <p className="empty-state">Keine Spieler für Saison 2026 gefunden.</p>}
        {spieler !== null && spieler.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Verein</th>
                <th>Position</th>
                <th className="num">Alter</th>
                <th className="num">Marktwert</th>
                <th className="num">Residuum %</th>
                <th className="num">Prognosepunkte</th>
                <th className="num">Punkte/Mio.</th>
                <th className="num">Startelf-Quote</th>
                <th className="num">Ausfälle (Vorj.)</th>
                <th>Tags</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {spieler.slice(0, 100).map((s) => (
                <tr key={s.player_id} onClick={() => setSelected(s.player_id)} style={{ cursor: "pointer" }}>
                  <td>{s.name ?? "–"}</td>
                  <td>{s.team_name ?? "–"}</td>
                  <td>{s.position ? POSITION_LABEL[s.position] : "–"}</td>
                  <td className="num">{s.age ?? "–"}</td>
                  <td className="num">{eur(s.market_value)}</td>
                  <td className="num">{pct(s.residual_pct)}</td>
                  <td className="num">{s.predicted_points != null ? s.predicted_points.toFixed(0) : "–"}</td>
                  <td className="num">{s.punkte_pro_million != null ? s.punkte_pro_million.toFixed(1) : "–"}</td>
                  <td className="num">{pct(s.startelf_quote)}</td>
                  <td className="num">{s.verletzung ?? 0}V / {s.sperre ?? 0}S</td>
                  <td>
                    {!s.hat_vorsaison && <span className="tag warn">ohne Vorsaison</span>}
                    {s.vorsaison_herkunft === "abgeleitet" && <span className="tag neutral">Vorsaison rekonstruiert</span>}
                  </td>
                  <td>
                    <button
                      className="btn-ghost"
                      title={aktiv ? `Zu „${aktiv.name}" hinzufügen` : "Erst einen Kaderentwurf anlegen"}
                      aria-label={`${s.name ?? "Spieler"} zum Entwurf hinzufügen`}
                      onClick={(e) => zumEntwurfHinzufuegen(s, e)}
                    >
                      <Icon name="add" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {spieler !== null && spieler.length > 100 && (
          <p className="footnote">{spieler.length - 100} weitere Spieler nicht angezeigt (Grundgerüst, kein „Mehr laden" implementiert).</p>
        )}
        {rekonstruiert.length > 0 && (
          <p className="footnote">
            „Vorsaison rekonstruiert": Startelf-Quote und Ausfallgründe von {rekonstruiert.length} Spielern aus Spieltagsdaten
            abgeleitet, weil die kicker-Saisondatei den Vorjahresverein bei Ligawechslern nicht listet. Rekonstruiert am{" "}
            {rekonstruiertStand ? new Date(rekonstruiertStand).toLocaleString("de-DE") : "–"}.
          </p>
        )}
      </div>

      {selected && <SpielerDrawer playerId={selected} liga={LIGA} onClose={() => setSelected(null)} />}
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
            {detail.team_name} · {detail.position ? POSITION_LABEL[detail.position] : "–"} · Marktwert {eur(detail.market_value)}
            {detail.predicted_price != null && <> · Preisprognose {eur(detail.predicted_price)} ({pct(detail.residual_pct)})</>}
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
