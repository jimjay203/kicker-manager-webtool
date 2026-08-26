// Typisierte fetch()-Wrapper für alle Backend-Endpoints, plus geteilte
// Formatierhelfer. Alle Aufrufe sind relative fetch('/api/...') -- im
// Produktivbetrieb same-origin (FastAPI liefert auch das Frontend aus), in
// der Entwicklung über den Vite-Proxy (vite.config.ts).

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

function qs(params: Record<string, string | number | boolean | string[] | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined) continue;
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x));
    else p.append(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

// -- Typen -------------------------------------------------------------

export type Position = "GOALKEEPER" | "DEFENDER" | "MIDFIELDER" | "FORWARD";

export interface Spieler {
  player_id: string;
  season_id: string;
  liga: number;
  jahr: number;
  position: Position | null;
  team_id: string | null;
  team_name: string | null;
  name: string | null;
  age: number | null;
  market_value: number | null;
  predicted_price: number | null;
  residual_pct: number | null;
  predicted_points: number | null;
  hat_vorsaison: 0 | 1 | null;
  punkte_pro_million: number | null;
  startelf_quote: number | null;
  einsatzquote: number | null;
  verletzung: number | null;
  sperre: number | null;
  sonstige: number | null;
  goals_above_xg: number | null;
  vorsaison_herkunft: "payload" | "abgeleitet" | null;
  vorsaison_source_fetched_at: string | null;
}

export interface SpielerKennzahlen {
  kandidaten: number;
  median_residuum: number | null;
  unterbewertet: number;
  avg_prognosepunkte: number | null;
}

export interface SpielerListe {
  season_id: string;
  liga: number;
  n: number;
  spieler: Spieler[];
}

export interface Annotation {
  id: number;
  entity_typ: string;
  entity_id: string;
  schluessel: string;
  wert: string | null;
  konfidenz: number | null;
  gueltig_ab: string;
  gueltig_bis: string | null;
  quelle: string | null;
  notiz: string | null;
  erfasst_am: string;
}

export interface SpielerDetail extends Spieler {
  birthday: string | null;
  punkte_historie: { jahr: number; rating_sum: number | null; market_value: number | null }[];
  annotationen: Annotation[];
}

export interface AnnotationTyp {
  schluessel: string;
  entity_typ: string;
  wertebereich: string | null;
  ist_fakt: number;
  beschreibung: string | null;
}

export interface SzenarioKurz {
  id: number;
  name: string;
  season_id: string;
  notiz: string | null;
  erstellt_am: string;
  n_spieler: number;
}

export interface SzenarioSpieler {
  player_id: string;
  name: string | null;
  position: Position | null;
  team_id: string | null;
  team_name: string | null;
  market_value: number | null;
}

export type Quotenbelegung = Record<Position, number>;

export interface SzenarioDetail {
  id: number;
  name: string;
  season_id: string;
  liga: number;
  budget: number;
  kosten: number;
  restbudget: number;
  quoten: Quotenbelegung;
  belegt: Quotenbelegung;
  spieler: SzenarioSpieler[];
}

export interface SolverSpieler {
  player_id: string;
  name: string | null;
  position_2026: Position | null;
  verein_2026: string | null;
  market_value_2026: number | null;
  predicted_points_2026: number | null;
}

export interface SolverVorschlag {
  total_points: number;
  total_cost: number;
  spieler: SolverSpieler[];
}

export interface SimulationZusammenfassung {
  n: number;
  mean: number;
  median: number;
  q10: number;
  q25: number;
  q75: number;
  min: number;
  max: number;
}

export interface SimulationErgebnis {
  simulation_lauf_id: number;
  zusammenfassung: SimulationZusammenfassung;
  verteilung: number[];
}

export interface Meldung {
  meldung_id: number;
  player_extern: string | null;
  spieler_name: string | null;
  team_extern: string | null;
  status_code: string | null;
  grund: string | null;
  rohtext: string | null;
  abgerufen_am: string;
  zugeordnet_player_id: string | null;
  suggested_player_id: string | null;
  confidence: number | null;
}

export interface QuellenStatus {
  quelle: string;
  letzter_abruf: string | null;
  n_abrufe: number;
}

export interface IngestStatus {
  quellen: QuellenStatus[];
  aktueller_lauf: { quelle: string | null; gestartet_am: string | null; status: string | null; meldung: string | null };
}

export interface Regelpruefung {
  konstanten_je_saison: { liga: number; jahr: number; starter_bonus: string; assist_bonus: string }[];
  notenformel_verstoesse: { liga: number; jahr: number; n: number }[];
}

export interface Modellguete {
  preismodell: { season_id: string; model_r2: number | null; computed_at: string; n: number }[];
  punktemodell: { season_id: string; model_r2: number | null; computed_at: string; n: number }[];
}

export interface Uebergang {
  player_id: string;
  name: string | null;
  season_id_von: string;
  season_id_nach: string;
  liga_von: number;
  team_id_von: string | null;
  team_name_von: string | null;
  team_id_nach: string | null;
  team_name_nach: string | null;
  position: Position;
  punkte_von: number;
  punkte_nach: number;
  veraenderung_pct: number | null;
  marktwert_nach: number | null;
  einsatzquote_nach: number | null;
  mit_klub_aufgestiegen: boolean;
  individuell_aufgestiegen: boolean;
  wechsel_intern: boolean;
}

export interface NeulingeListe {
  n: number;
  baseline_nach_position: Record<string, number>;
  uebergaenge: Uebergang[];
}

export interface NeulingeKennzahlen {
  neulinge: number;
  avg_punkte_normiert: number | null;
  avg_veraenderung_pct: number | null;
  anteil_stammplatz: number | null;
}

export interface ZielvereinRanking {
  team_id: string;
  name: string | null;
  n: number;
  avg_punkte_nach: number;
}

export interface Verein {
  team_id: string;
  name: string;
  spiele: number;
  weisse_westen: number;
  weisse_westen_quote: number;
  tore: number;
  gegentore: number;
  xga_schnitt: number;
  xpts_differenz: number;
  annotationen: Record<string, string>;
}

// -- Client --------------------------------------------------------------

export const api = {
  players: {
    liste: (liga: number, saison = 2026) =>
      fetch(`/api/players${qs({ liga, saison })}`).then((r) => handle<SpielerListe>(r)),
    kennzahlen: (liga: number, saison = 2026) =>
      fetch(`/api/players/kennzahlen${qs({ liga, saison })}`).then((r) => handle<SpielerKennzahlen>(r)),
    detail: (playerId: string, liga: number, saison = 2026) =>
      fetch(`/api/players/${playerId}${qs({ liga, saison })}`).then((r) => handle<SpielerDetail>(r)),
  },
  annotations: {
    typen: () => fetch("/api/annotations/types").then((r) => handle<{ typen: AnnotationTyp[] }>(r)),
    liste: (entityTyp: string, entityId: string) =>
      fetch(`/api/annotations${qs({ entity_typ: entityTyp, entity_id: entityId })}`).then((r) =>
        handle<{ annotationen: Annotation[] }>(r),
      ),
    speichern: (eingabe: {
      entity_typ: string; entity_id: string; schluessel: string;
      wert?: string; konfidenz?: number; quelle?: string; notiz?: string;
    }) =>
      fetch("/api/annotations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(eingabe),
      }).then((r) => handle<{ status: string; gueltig_ab: string }>(r)),
  },
  squad: {
    szenarien: (liga: number, saison = 2026) =>
      fetch(`/api/squad/scenarios${qs({ liga, saison })}`).then((r) =>
        handle<{ season_id: string; szenarien: SzenarioKurz[] }>(r),
      ),
    anlegen: (name: string, liga: number, saison = 2026) =>
      fetch("/api/squad/scenarios", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, liga, saison }),
      }).then((r) => handle<{ id: number; season_id: string }>(r)),
    detail: (id: number) => fetch(`/api/squad/scenarios/${id}`).then((r) => handle<SzenarioDetail>(r)),
    spielerHinzufuegen: (szenarioId: number, playerId: string) =>
      fetch(`/api/squad/scenarios/${szenarioId}/players/${playerId}`, { method: "POST" }).then((r) =>
        handle<{ status: string }>(r),
      ),
    spielerEntfernen: (szenarioId: number, playerId: string) =>
      fetch(`/api/squad/scenarios/${szenarioId}/players/${playerId}`, { method: "DELETE" }).then((r) =>
        handle<{ status: string }>(r),
      ),
    solve: (szenarioId: number, nAlternativen = 3) =>
      fetch(`/api/squad/scenarios/${szenarioId}/solve${qs({ n_alternativen: nAlternativen })}`, {
        method: "POST",
      }).then((r) => handle<{ vorschlaege: SolverVorschlag[] }>(r)),
    uebernehmen: (szenarioId: number, playerIds: string[]) =>
      fetch(`/api/squad/scenarios/${szenarioId}/uebernehmen`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ player_ids: playerIds }),
      }).then((r) => handle<{ status: string }>(r)),
    simulieren: (szenarioId: number, nSeasons = 3000) =>
      fetch(`/api/squad/scenarios/${szenarioId}/simulieren${qs({ n_seasons: nSeasons })}`, {
        method: "POST",
      }).then((r) => handle<SimulationErgebnis>(r)),
  },
  newsQueue: {
    liste: (status: "offen" | "erledigt") =>
      fetch(`/api/news-queue${qs({ status })}`).then((r) => handle<{ n: number; meldungen: Meldung[] }>(r)),
    bestaetigen: (meldungId: number, playerId: string) =>
      fetch(`/api/news-queue/${meldungId}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ player_id: playerId }),
      }).then((r) => handle<{ status: string; annotation_id: number }>(r)),
    ablehnen: (meldungId: number) =>
      fetch(`/api/news-queue/${meldungId}/reject`, { method: "POST" }).then((r) => handle<{ status: string }>(r)),
    massenbestaetigen: (minConfidence: number) =>
      fetch("/api/news-queue/massenbestaetigen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ min_confidence: minConfidence }),
      }).then((r) => handle<{ n: number }>(r)),
  },
  ingestStatus: {
    status: () => fetch("/api/ingest-status").then((r) => handle<IngestStatus>(r)),
    trigger: (quelle: string) =>
      fetch(`/api/ingest-status/trigger${qs({ quelle })}`, { method: "POST" }).then((r) => handle(r)),
    regelpruefung: () => fetch("/api/ingest-status/regelpruefung").then((r) => handle<Regelpruefung>(r)),
    modellguete: () => fetch("/api/ingest-status/modellguete").then((r) => handle<Modellguete>(r)),
  },
  vereine: {
    liste: (liga = 1) =>
      fetch(`/api/vereine${qs({ liga })}`).then((r) => handle<{ liga: number; vereine: Verein[]; hinweis?: string }>(r)),
  },
  spieltag: {
    get: (nummer?: number) =>
      fetch(`/api/spieltag${qs({ nummer })}`).then((r) => handle<{ verfuegbar: boolean; grund?: string; hinweis?: string }>(r)),
  },
  neulinge: {
    liste: (segment?: string[], position?: string[]) =>
      fetch(`/api/neulinge${qs({ segment, position })}`).then((r) => handle<NeulingeListe>(r)),
    kennzahlen: () => fetch("/api/neulinge/kennzahlen").then((r) => handle<NeulingeKennzahlen>(r)),
    zielvereinRanking: () =>
      fetch("/api/neulinge/zielverein-ranking").then((r) => handle<{ ranking: ZielvereinRanking[] }>(r)),
  },
  health: () => fetch("/api/health").then((r) => handle<{ status: string }>(r)),
};

// -- Formatierhelfer -------------------------------------------------------

export function eur(v: number | null): string {
  if (v == null) return "–";
  return `${(v / 1_000_000).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Mio. €`;
}

export function pct(v: number | null): string {
  if (v == null) return "–";
  return `${(v * 100).toFixed(0)} %`;
}

export function num(v: number | null, digits = 1): string {
  if (v == null) return "–";
  return v.toLocaleString("de-DE", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function datum(iso: string | null): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString("de-DE");
}

// Diakritika-unempfindlicher Textvergleich (z. B. Namensfilter) -- NFKD
// zerlegt Buchstabe+Akzent, die kombinierenden Zeichen (U+0300-U+036F)
// werden anschließend entfernt.
export function normalize(s: string): string {
  return s
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

export const POSITION_LABEL: Record<Position, string> = {
  GOALKEEPER: "TW",
  DEFENDER: "ABW",
  MIDFIELDER: "MIT",
  FORWARD: "STU",
};
