import { useEffect, useState } from "react";
import { api } from "../api";

/** Vor dem 28.08.2026 gibt es hier nichts zu sehen. Die Seite existiert
 * trotzdem schon, damit die Navigation später nicht umgebaut werden muss. */
export function SpieltagPage() {
  const [data, setData] = useState<{ verfuegbar: boolean; grund?: string; hinweis?: string } | null>(null);

  useEffect(() => {
    api.spieltag.get().then(setData);
  }, []);

  return (
    <div className="card">
      {data === null && <p className="empty-state">Lädt …</p>}
      {data && !data.verfuegbar && <p className="empty-state">{data.grund}</p>}
      {data?.verfuegbar && <p>{data.hinweis ?? "Noch nicht implementiert."}</p>}
    </div>
  );
}
