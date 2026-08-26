import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, eur, normalize, pct, POSITION_LABEL, type AnnotationTyp, type Spieler, type SpielerDetail, type SpielerKennzahlen } from "../api";
import { Icon } from "../Icon";
import { useAktiverEntwurf } from "../aktiverEntwurf";

// Werkzeug ist bewusst auf Liga 1 (Bundesliga) eingeschränkt -- nur die
// Bundesliga wird tatsächlich gespielt, siehe README.md.
const LIGA = 1;

interface AuswahlOption {
  value: string;
  label: string;
}

// Filterart pro Spalte -- "wert" liefert für Text-/Bereichsfilter UND
// Sortierung denselben Wert, damit beide immer zusammenpassen (Filtereingabe
// in derselben Einheit wie die angezeigte Zahl, z. B. Marktwert in Mio.).
type SpaltenFilter =
  | { art: "text" }
  | { art: "auswahl"; optionen: (alle: Spieler[]) => AuswahlOption[]; passt: (s: Spieler, wert: string) => boolean }
  | { art: "chips"; optionen: AuswahlOption[]; passt: (s: Spieler, werte: string[]) => boolean }
  | { art: "bereich" };

interface Spalte {
  key: string;
  label: string;
  // Beschriftung im eigenen Filterbereich, falls abweichend von `label` --
  // dort ist Platz, die Einheit zu nennen ("Marktwert (Mio. €)"), im engen
  // Tabellenkopf war dafür keiner.
  filterLabel?: string;
  num?: boolean;
  standardRichtung?: "asc" | "desc";
  wert: (s: Spieler) => string | number | null;
  filter: SpaltenFilter;
  render: (s: Spieler) => ReactNode;
}

const TAG_OPTIONEN: { value: string; label: string; passt: (s: Spieler) => boolean }[] = [
  { value: "ohne", label: "ohne Vorsaison", passt: (s) => !s.hat_vorsaison },
  { value: "rekon", label: "Vorsaison rekonstruiert", passt: (s) => s.vorsaison_herkunft === "abgeleitet" },
  {
    value: "keine",
    label: "ohne Markierung",
    passt: (s) => !!s.hat_vorsaison && s.vorsaison_herkunft !== "abgeleitet",
  },
];

const SPALTEN: Spalte[] = [
  {
    key: "name",
    label: "Name",
    wert: (s) => s.name,
    filter: { art: "text" },
    render: (s) => s.name ?? "–",
  },
  {
    key: "team_name",
    label: "Verein",
    wert: (s) => s.team_name,
    filter: {
      art: "auswahl",
      optionen: (alle) => {
        const namen = new Set(alle.map((s) => s.team_name).filter((n): n is string => n != null));
        return [...namen].sort((a, b) => a.localeCompare(b, "de")).map((n) => ({ value: n, label: n }));
      },
      passt: (s, wert) => s.team_name === wert,
    },
    render: (s) => s.team_name ?? "–",
  },
  {
    key: "position",
    label: "Position",
    wert: (s) => (s.position ? POSITION_LABEL[s.position] : null),
    filter: {
      art: "chips",
      optionen: Object.entries(POSITION_LABEL).map(([value, label]) => ({ value, label })),
      passt: (s, werte) => s.position != null && werte.includes(s.position),
    },
    render: (s) => (s.position ? POSITION_LABEL[s.position] : "–"),
  },
  {
    key: "age",
    label: "Alter",
    filterLabel: "Alter (Jahre)",
    num: true,
    wert: (s) => s.age,
    filter: { art: "bereich" },
    render: (s) => s.age ?? "–",
  },
  {
    key: "market_value",
    label: "Marktwert",
    filterLabel: "Marktwert (Mio. €)",
    num: true,
    standardRichtung: "desc",
    wert: (s) => (s.market_value != null ? s.market_value / 1_000_000 : null),
    filter: { art: "bereich" },
    render: (s) => eur(s.market_value),
  },
  {
    key: "residual_pct",
    label: "Residuum %",
    filterLabel: "Residuum (%)",
    num: true,
    wert: (s) => (s.residual_pct != null ? s.residual_pct * 100 : null),
    filter: { art: "bereich" },
    render: (s) => pct(s.residual_pct),
  },
  {
    key: "predicted_points",
    label: "Prognosepunkte",
    num: true,
    standardRichtung: "desc",
    wert: (s) => s.predicted_points,
    filter: { art: "bereich" },
    render: (s) => (s.predicted_points != null ? s.predicted_points.toFixed(0) : "–"),
  },
  {
    key: "punkte_pro_million",
    label: "Punkte/Mio.",
    num: true,
    standardRichtung: "desc",
    wert: (s) => s.punkte_pro_million,
    filter: { art: "bereich" },
    render: (s) => (s.punkte_pro_million != null ? s.punkte_pro_million.toFixed(1) : "–"),
  },
  {
    key: "startelf_quote",
    label: "Startelf-Quote",
    filterLabel: "Startelf-Quote (%)",
    num: true,
    standardRichtung: "desc",
    wert: (s) => (s.startelf_quote != null ? s.startelf_quote * 100 : null),
    filter: { art: "bereich" },
    render: (s) => pct(s.startelf_quote),
  },
  {
    key: "ausfaelle",
    label: "Ausfälle (Vorj.)",
    filterLabel: "Ausfälle Vorjahr (Anzahl)",
    num: true,
    wert: (s) => (s.verletzung ?? 0) + (s.sperre ?? 0),
    filter: { art: "bereich" },
    render: (s) => `${s.verletzung ?? 0}V / ${s.sperre ?? 0}S`,
  },
  {
    key: "tags",
    label: "Tags",
    wert: (s) =>
      !s.hat_vorsaison ? "ohne Vorsaison" : s.vorsaison_herkunft === "abgeleitet" ? "Vorsaison rekonstruiert" : null,
    filter: {
      art: "chips",
      optionen: TAG_OPTIONEN.map(({ value, label }) => ({ value, label })),
      passt: (s, werte) => werte.some((w) => TAG_OPTIONEN.find((t) => t.value === w)?.passt(s)),
    },
    render: (s) => (
      <>
        {!s.hat_vorsaison && <span className="tag warn">ohne Vorsaison</span>}
        {s.vorsaison_herkunft === "abgeleitet" && <span className="tag neutral">Vorsaison rekonstruiert</span>}
      </>
    ),
  },
];

interface FilterZustand {
  text?: string;
  auswahl?: string;
  werte?: string[];
  von?: string;
  bis?: string;
}

type SortZustand = { key: string; richtung: "asc" | "desc" };

export function SpielerPage() {
  const [spieler, setSpieler] = useState<Spieler[] | null>(null);
  const [kennzahlen, setKennzahlen] = useState<SpielerKennzahlen | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);
  const [filter, setFilter] = useState<Record<string, FilterZustand>>({});
  const [sort, setSort] = useState<SortZustand>({ key: "residual_pct", richtung: "asc" });
  const { aktiv } = useAktiverEntwurf();

  useEffect(() => {
    api.players
      .liste(LIGA)
      .then((d) => setSpieler(d.spieler))
      .catch((e) => setError(e.message));
    api.players.kennzahlen(LIGA).then(setKennzahlen);
  }, []);

  // Nur "auswahl" hängt von den Daten ab (z. B. die tatsächlich
  // vorkommenden Vereine) -- "chips" hat feste Optionen und wird direkt aus
  // sp.filter.optionen gelesen, kein Memo nötig.
  const auswahlOptionen = useMemo(() => {
    const map: Record<string, AuswahlOption[]> = {};
    for (const sp of SPALTEN) {
      if (sp.filter.art === "auswahl") map[sp.key] = sp.filter.optionen(spieler ?? []);
    }
    return map;
  }, [spieler]);

  const gefiltert = useMemo(() => {
    return (spieler ?? []).filter((s) =>
      SPALTEN.every((sp) => {
        const fz = filter[sp.key];
        if (!fz) return true;
        if (sp.filter.art === "text") {
          if (!fz.text) return true;
          const wert = sp.wert(s);
          return wert != null && normalize(String(wert)).includes(normalize(fz.text));
        }
        if (sp.filter.art === "auswahl") {
          if (!fz.auswahl) return true;
          return sp.filter.passt(s, fz.auswahl);
        }
        if (sp.filter.art === "chips") {
          if (!fz.werte || fz.werte.length === 0) return true;
          return sp.filter.passt(s, fz.werte);
        }
        // Bereich: leere/unlesbare Grenzen ignorieren, Zeilen ohne Wert
        // fallen bei aktiver Grenze raus (können sie nicht erfüllen).
        const wert = sp.wert(s);
        if (fz.von) {
          const von = Number(fz.von);
          if (!Number.isNaN(von) && (wert == null || Number(wert) < von)) return false;
        }
        if (fz.bis) {
          const bis = Number(fz.bis);
          if (!Number.isNaN(bis) && (wert == null || Number(wert) > bis)) return false;
        }
        return true;
      }),
    );
  }, [spieler, filter]);

  const sortiert = useMemo(() => {
    const spalte = SPALTEN.find((sp) => sp.key === sort.key);
    if (!spalte) return gefiltert;
    const richtung = sort.richtung === "asc" ? 1 : -1;
    const tiebreak = (a: Spieler, b: Spieler) => (a.name ?? "").localeCompare(b.name ?? "", "de");
    return [...gefiltert].sort((a, b) => {
      const wa = spalte.wert(a);
      const wb = spalte.wert(b);
      // NULL-Werte immer ans Ende, unabhängig von der Richtung -- spiegelt
      // "ORDER BY … NULLS LAST" des Backends.
      if (wa == null && wb == null) return tiebreak(a, b);
      if (wa == null) return 1;
      if (wb == null) return -1;
      const cmp = typeof wa === "string" && typeof wb === "string" ? wa.localeCompare(wb, "de") : (wa as number) - (wb as number);
      return cmp !== 0 ? cmp * richtung : tiebreak(a, b);
    });
  }, [gefiltert, sort]);

  const sortieren = (sp: Spalte) => {
    setSort((prev) =>
      prev.key === sp.key
        ? { key: sp.key, richtung: prev.richtung === "asc" ? "desc" : "asc" }
        : { key: sp.key, richtung: sp.standardRichtung ?? "asc" },
    );
  };

  const filterAktualisieren = (key: string, teil: FilterZustand) =>
    setFilter((f) => ({ ...f, [key]: { ...f[key], ...teil } }));

  const chipUmschalten = (key: string, value: string) =>
    setFilter((f) => {
      const werte = f[key]?.werte ?? [];
      return {
        ...f,
        [key]: { ...f[key], werte: werte.includes(value) ? werte.filter((v) => v !== value) : [...werte, value] },
      };
    });

  const filterAktiv = Object.values(filter).some(
    (fz) => fz && (fz.text || fz.auswahl || fz.werte?.length || fz.von || fz.bis),
  );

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

      <div className="card" style={{ marginBottom: "var(--space-4)" }}>
        <span className="card-kicker">Auswahl</span>
        <h3>Filter</h3>
        <div className="filter-raster">
          {SPALTEN.map((sp) => {
            const feldLabel = sp.filterLabel ?? sp.label;
            const feldId = `filter-${sp.key}`;
            return (
              <div key={sp.key} className={`filter-feld${sp.filter.art === "chips" ? " filter-feld-breit" : ""}`}>
                {sp.filter.art === "text" && (
                  <>
                    <label className="filter-feld-label" htmlFor={feldId}>
                      {feldLabel}
                    </label>
                    <input
                      id={feldId}
                      type="text"
                      value={filter[sp.key]?.text ?? ""}
                      onChange={(e) => filterAktualisieren(sp.key, { text: e.target.value })}
                      placeholder="suchen"
                      aria-label={`${sp.label} filtern`}
                    />
                  </>
                )}
                {sp.filter.art === "auswahl" && (
                  <>
                    <label className="filter-feld-label" htmlFor={feldId}>
                      {feldLabel}
                    </label>
                    <select
                      id={feldId}
                      value={filter[sp.key]?.auswahl ?? ""}
                      onChange={(e) => filterAktualisieren(sp.key, { auswahl: e.target.value })}
                      aria-label={`${sp.label} filtern`}
                    >
                      <option value="">alle</option>
                      {(auswahlOptionen[sp.key] ?? []).map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  </>
                )}
                {sp.filter.art === "chips" && (
                  <>
                    <span className="filter-feld-label" id={feldId}>
                      {feldLabel}
                    </span>
                    <div className="filter-chips" role="group" aria-labelledby={feldId}>
                      {sp.filter.optionen.map((o) => {
                        const aktiv = filter[sp.key]?.werte?.includes(o.value) ?? false;
                        return (
                          <button
                            key={o.value}
                            type="button"
                            className="chip"
                            aria-pressed={aktiv}
                            onClick={() => chipUmschalten(sp.key, o.value)}
                          >
                            {o.label}
                          </button>
                        );
                      })}
                    </div>
                  </>
                )}
                {sp.filter.art === "bereich" && (
                  <>
                    <span className="filter-feld-label" id={feldId}>
                      {feldLabel}
                    </span>
                    <div className="filter-bereich" role="group" aria-labelledby={feldId}>
                      <input
                        type="number"
                        value={filter[sp.key]?.von ?? ""}
                        onChange={(e) => filterAktualisieren(sp.key, { von: e.target.value })}
                        placeholder="min"
                        aria-label={`${sp.label} von`}
                      />
                      <input
                        type="number"
                        value={filter[sp.key]?.bis ?? ""}
                        onChange={(e) => filterAktualisieren(sp.key, { bis: e.target.value })}
                        placeholder="max"
                        aria-label={`${sp.label} bis`}
                      />
                    </div>
                  </>
                )}
              </div>
            );
          })}
        </div>
        <div className="filter-fuss">
          <span className="footnote">
            {sortiert.length} von {(spieler ?? []).length} Spielern
          </span>
          {filterAktiv && (
            <button className="btn-secondary" onClick={() => setFilter({})}>
              Filter zurücksetzen
            </button>
          )}
        </div>
      </div>

      <div className="card">
        <span className="card-kicker">Detail</span>
        <h3>Spielertabelle</h3>
        {error && <p className="error-state">Fehler: {error}</p>}
        {!error && spieler === null && <p className="empty-state">Lädt …</p>}
        {spieler !== null && spieler.length === 0 && <p className="empty-state">Keine Spieler für Saison 2026 gefunden.</p>}
        {spieler !== null && spieler.length > 0 && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {SPALTEN.map((sp) => (
                    <th key={sp.key} className={sp.num ? "num" : undefined} aria-sort={sort.key === sp.key ? (sort.richtung === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" className="th-sort" onClick={() => sortieren(sp)}>
                        {sp.label}
                        <Icon name={sort.key !== sp.key ? "unfold_more" : sort.richtung === "asc" ? "arrow_upward" : "arrow_downward"} />
                      </button>
                    </th>
                  ))}
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {sortiert.slice(0, 100).map((s) => (
                  <tr key={s.player_id} onClick={() => setSelected(s.player_id)} style={{ cursor: "pointer" }}>
                    {SPALTEN.map((sp) => (
                      <td key={sp.key} className={sp.num ? "num" : undefined}>
                        {sp.render(s)}
                      </td>
                    ))}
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
          </div>
        )}
        {spieler !== null && spieler.length > 0 && sortiert.length === 0 && <p className="empty-state">Kein Spieler passt zu den Filtern.</p>}
        {sortiert.length > 100 && <p className="footnote">{sortiert.length - 100} weitere Treffer nicht angezeigt – Filter verfeinern.</p>}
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
