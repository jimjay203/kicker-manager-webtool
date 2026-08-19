import { useCallback, useEffect, useState } from "react";

export interface AktiverEntwurf {
  id: number;
  name: string;
}

const STORAGE_KEY = "kicker-webtool-aktiver-entwurf";
const EVENT = "kicker-webtool-aktiver-entwurf-change";

function read(): AktiverEntwurf | null {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AktiverEntwurf;
  } catch {
    return null;
  }
}

/** Welcher Kaderentwurf ist gerade "aktiv" -- über Seiten hinweg (Spieler ->
 * Kader), damit "Zum Entwurf hinzufügen" auf der Spielerseite weiß, wohin
 * geschrieben wird. Persistiert in localStorage, ein CustomEvent hält
 * mehrere gleichzeitig gemountete Verbraucher synchron. */
export function useAktiverEntwurf() {
  const [aktiv, setAktivState] = useState<AktiverEntwurf | null>(read);

  useEffect(() => {
    const onChange = () => setAktivState(read());
    window.addEventListener(EVENT, onChange);
    return () => window.removeEventListener(EVENT, onChange);
  }, []);

  const setAktiv = useCallback((entwurf: AktiverEntwurf | null) => {
    if (entwurf) localStorage.setItem(STORAGE_KEY, JSON.stringify(entwurf));
    else localStorage.removeItem(STORAGE_KEY);
    setAktivState(entwurf);
    window.dispatchEvent(new Event(EVENT));
  }, []);

  return { aktiv, setAktiv };
}
