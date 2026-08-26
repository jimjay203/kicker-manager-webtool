import { useEffect, useMemo, useRef, useState } from "react";
import { normalize, type Spieler } from "./api";

// Durchsuchbares Dropdown zur Spieler-Auswahl -- ersetzt ein rohes
// "pl-k..."-Text-Eingabefeld (Meldungen-Prüfliste), das den Nutzer zwingt,
// eine kicker-Spieler-ID auswendig zu erkennen. Filtert live gegen den
// vollen Namen (deckt Nachname, Vorname oder Teilstrings ab), nicht nur
// gegen einen Anfangsbuchstaben -- das native <select>-Verhalten
// ("Buchstabe tippen springt zum ersten Treffer") wäre die schwächere
// Variante, diese Komponente kann mehr.

function nachname(name: string): string {
  const teile = name.trim().split(/\s+/);
  return teile[teile.length - 1] ?? name;
}

interface Props {
  players: Spieler[];
  value: string | null;
  onChange: (playerId: string | null) => void;
  placeholder?: string;
}

export function PlayerCombobox({ players, value, onChange, placeholder }: Props) {
  const [query, setQuery] = useState<string | null>(null); // null = zeigt den Namen des ausgewählten Spielers, kein aktiver Filter
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const sorted = useMemo(
    () => [...players].sort((a, b) => nachname(a.name ?? "").localeCompare(nachname(b.name ?? ""), "de")),
    [players],
  );

  const selected = players.find((p) => p.player_id === value) ?? null;

  const gefiltert = useMemo(() => {
    if (!query) return sorted;
    const q = normalize(query);
    return sorted.filter((p) => normalize(p.name ?? "").includes(q));
  }, [sorted, query]);

  useEffect(() => setActiveIndex(0), [gefiltert.length, open]);

  useEffect(() => {
    if (!open) return;
    const onClickOutside = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
        setQuery(null);
      }
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, [open]);

  const waehle = (p: Spieler) => {
    onChange(p.player_id);
    setQuery(null);
    setOpen(false);
    inputRef.current?.blur();
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open && (e.key === "ArrowDown" || e.key === "Enter")) {
      setOpen(true);
      return;
    }
    if (!open) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, gefiltert.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const p = gefiltert[activeIndex];
      if (p) waehle(p);
    } else if (e.key === "Escape") {
      setOpen(false);
      setQuery(null);
      inputRef.current?.blur();
    }
  };

  return (
    <div className="combobox" ref={wrapRef}>
      <input
        ref={inputRef}
        role="combobox"
        aria-expanded={open}
        aria-autocomplete="list"
        placeholder={placeholder ?? "Spieler suchen …"}
        title={selected ? `${selected.name} (${selected.team_name ?? "–"})` : undefined}
        value={query ?? (selected?.name ?? "")}
        onFocus={() => {
          setOpen(true);
          setQuery("");
        }}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
        style={{ width: 220 }}
      />
      {open && (
        <ul className="combobox-popover" role="listbox">
          {gefiltert.length === 0 && <li className="combobox-empty">Kein Spieler gefunden</li>}
          {gefiltert.slice(0, 50).map((p, i) => (
            <li
              key={p.player_id}
              role="option"
              aria-selected={p.player_id === value}
              className={`combobox-option${i === activeIndex ? " active" : ""}${p.player_id === value ? " selected" : ""}`}
              onMouseDown={(e) => e.preventDefault()} // verhindert blur vor dem Klick
              onMouseEnter={() => setActiveIndex(i)}
              onClick={() => waehle(p)}
            >
              <span>{p.name}</span>
              <span className="combobox-option-meta">{p.team_name ?? "–"}</span>
            </li>
          ))}
          {gefiltert.length > 50 && <li className="combobox-empty">{gefiltert.length - 50} weitere … Suche eingrenzen</li>}
        </ul>
      )}
    </div>
  );
}
