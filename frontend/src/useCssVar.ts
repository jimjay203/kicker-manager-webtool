import { useEffect, useState } from "react";

/** Liest eine CSS-Custom-Property zur Laufzeit aus -- Chart.js kann
 * `var(--x)` selbst nicht auflösen (anders als SVG/CSS-Boxen), deshalb
 * brauchen Chart-Komponenten den aufgelösten String. Reagiert auf
 * Theme-Wechsel (data-theme-Attribut) und System-Farbschema-Wechsel. */
export function useCssVar(name: string): string {
  const read = () => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const [value, setValue] = useState(read);

  useEffect(() => {
    const update = () => setValue(read());
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    media.addEventListener("change", update);
    return () => {
      observer.disconnect();
      media.removeEventListener("change", update);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name]);

  return value;
}
