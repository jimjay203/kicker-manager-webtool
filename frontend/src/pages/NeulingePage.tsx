import { useEffect, useMemo, useState } from "react";
import { api, eur, pct, POSITION_LABEL, type NeulingeKennzahlen, type Uebergang, type ZielvereinRanking } from "../api";
import { ScatterChart } from "../charts/ScatterChart";
import { HorizontalBarChart } from "../charts/BarChart";

const SEGMENTE: { value: string; label: string }[] = [
  { value: "mit_klub_aufgestiegen", label: "mit Klub aufgestiegen" },
  { value: "individuell_aufgestiegen", label: "individuell aufgestiegen" },
  { value: "wechsel_intern", label: "Vereinswechsel Liga-intern" },
];

const POSITIONEN: { value: string; label: string }[] = [
  { value: "GOALKEEPER", label: "TW" },
  { value: "DEFENDER", label: "ABW" },
  { value: "MIDFIELDER", label: "MIT" },
  { value: "FORWARD", label: "STU" },
];

export function NeulingePage() {
  const [segmente, setSegmente] = useState<string[]>(SEGMENTE.map((s) => s.value));
  const [positionen, setPositionen] = useState<string[]>([]);
  const [uebergaenge, setUebergaenge] = useState<Uebergang[] | null>(null);
  const [baseline, setBaseline] = useState<Record<string, number>>({});
  const [kennzahlen, setKennzahlen] = useState<NeulingeKennzahlen | null>(null);
  const [ranking, setRanking] = useState<ZielvereinRanking[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setUebergaenge(null);
    api.neulinge
      .liste(segmente, positionen.length ? positionen : undefined)
      .then((d) => {
        setUebergaenge(d.uebergaenge);
        setBaseline(d.baseline_nach_position);
      })
      .catch((e) => setError(e.message));
  }, [segmente, positionen]);

  useEffect(() => {
    api.neulinge.kennzahlen().then(setKennzahlen).catch((e) => setError(e.message));
    api.neulinge.zielvereinRanking().then((d) => setRanking(d.ranking)).catch((e) => setError(e.message));
  }, []);

  const scatter = useMemo(
    () => (uebergaenge ?? []).filter((u) => u.marktwert_nach != null).map((u) => ({ x: u.marktwert_nach! / 1_000_000, y: u.punkte_nach })),
    [uebergaenge],
  );

  const relativeLeistung = useMemo(() => {
    const gruppen: Record<string, number[]> = {};
    for (const u of uebergaenge ?? []) {
      const label = POSITIONEN.find((p) => p.value === u.position)?.label ?? u.position;
      (gruppen[label] ??= []).push(u.punkte_nach);
    }
    const labels = Object.keys(gruppen);
    const values = labels.map((l) => {
      const pos = POSITIONEN.find((p) => p.label === l)?.value;
      const basis = pos ? baseline[pos] : undefined;
      const schnitt = gruppen[l].reduce((a, b) => a + b, 0) / gruppen[l].length;
      return basis ? (schnitt / basis - 1) * 100 : 0;
    });
    return { labels, values };
  }, [uebergaenge, baseline]);

  const toggle = (list: string[], setList: (v: string[]) => void, value: string) =>
    setList(list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

  return (
    <div>
      {error && <p className="error-state">Fehler: {error}</p>}

      <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap", marginBottom: "var(--space-3)" }}>
        {SEGMENTE.map((s) => (
          <button key={s.value} className="chip" aria-pressed={segmente.includes(s.value)} onClick={() => toggle(segmente, setSegmente, s.value)}>
            {s.label}
          </button>
        ))}
      </div>
      <div style={{ display: "flex", gap: "var(--space-2)", marginBottom: "var(--space-4)" }}>
        {POSITIONEN.map((p) => (
          <button key={p.value} className="chip" aria-pressed={positionen.includes(p.value)} onClick={() => toggle(positionen, setPositionen, p.value)}>
            {p.label}
          </button>
        ))}
      </div>

      <div className="grid" style={{ marginBottom: "var(--space-4)" }}>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Neulinge (6 Saisons)</h3>
          <div className="value-hero">{kennzahlen?.neulinge ?? "–"}</div>
        </div>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Ø Punkte normiert</h3>
          <div className="value-hero">{kennzahlen?.avg_punkte_normiert != null ? kennzahlen.avg_punkte_normiert.toFixed(0) : "–"}</div>
        </div>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Ø Veränderung ggü. Vorsaison</h3>
          <div className="value-hero">{pct(kennzahlen?.avg_veraenderung_pct ?? null)}</div>
        </div>
        <div className="card" style={{ gridColumn: "span 3" }}>
          <span className="card-kicker">Zustand</span>
          <h3>Mit Stammplatz</h3>
          <div className="value-hero">
            {kennzahlen?.anteil_stammplatz != null ? `${(kennzahlen.anteil_stammplatz * 100).toFixed(0)} %` : "–"}
            <span className="unit">Einsatzquote ≥ 60 %</span>
          </div>
        </div>
      </div>

      <div className="grid" style={{ marginBottom: "var(--space-4)" }}>
        <div className="card" style={{ gridColumn: "span 8" }}>
          <span className="card-kicker">Verlauf</span>
          <h3>Marktwert × erreichte Punkte</h3>
          <div style={{ height: 280 }}>
            {uebergaenge === null ? <p className="empty-state">Lädt …</p> : <ScatterChart points={scatter} xLabel="Marktwert Zielsaison (Mio. €)" yLabel="Punkte normiert" />}
          </div>
        </div>
        <div className="card" style={{ gridColumn: "span 4" }}>
          <span className="card-kicker">Verlauf</span>
          <h3>Relative Leistung nach Position</h3>
          <div style={{ height: 280 }}>
            {uebergaenge === null ? (
              <p className="empty-state">Lädt …</p>
            ) : (
              <HorizontalBarChart labels={relativeLeistung.labels} values={relativeLeistung.values} signed />
            )}
          </div>
          <p className="footnote">Ø Punkte normiert der Neulinge ggü. etablierten Spielern derselben Position und Zielsaison, in %.</p>
        </div>
      </div>

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Detail</span>
        <h3>Übergangstabelle</h3>
        {uebergaenge === null && <p className="empty-state">Lädt …</p>}
        {uebergaenge !== null && uebergaenge.length === 0 && (
          <p className="empty-state">Keine Übergänge im Filter. Segment oder Position lockern.</p>
        )}
        {uebergaenge !== null && uebergaenge.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Herkunft</th>
                <th>Zielverein</th>
                <th>Position</th>
                <th className="num">Marktwert (Ziel)</th>
                <th className="num">Punkte (Vorsaison)</th>
                <th className="num">Punkte (Zielsaison)</th>
                <th className="num">Veränderung %</th>
                <th className="num">Einsatzquote (Ziel)</th>
              </tr>
            </thead>
            <tbody>
              {uebergaenge.slice(0, 100).map((u) => (
                <tr key={`${u.player_id}-${u.season_id_nach}`}>
                  <td>{u.name ?? "–"}</td>
                  <td>{u.team_name_von ?? "–"} (Liga {u.liga_von})</td>
                  <td>{u.team_name_nach ?? "–"}</td>
                  <td>{POSITION_LABEL[u.position]}</td>
                  <td className="num">{eur(u.marktwert_nach)}</td>
                  <td className="num">{u.punkte_von.toFixed(0)}</td>
                  <td className="num">{u.punkte_nach.toFixed(0)}</td>
                  <td className="num">{pct(u.veraenderung_pct)}</td>
                  <td className="num">{u.einsatzquote_nach != null ? `${(u.einsatzquote_nach * 100).toFixed(0)} %` : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <span className="card-kicker">Deutung</span>
        <h3>Zielverein-Ranking</h3>
        <p className="footnote">Ø Punkte normiert je Zielverein unter dessen Neulingen, Mindeststichprobe 3.</p>
        {ranking === null && <p className="empty-state">Lädt …</p>}
        {ranking !== null && ranking.length === 0 && <p className="empty-state">Keine Vereine mit ausreichender Stichprobe.</p>}
        {ranking !== null && ranking.length > 0 && (
          <ul>
            {ranking.slice(0, 10).map((r) => (
              <li key={r.team_id}>
                {r.name ?? r.team_id} — {r.avg_punkte_nach.toFixed(0)} Punkte Ø ({r.n} Neulinge)
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
