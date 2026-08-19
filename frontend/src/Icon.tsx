import "material-symbols/outlined.css";

/** Material-Symbols-Icon statt Emoji -- selbst gehostetes npm-Paket, keine
 * Google-Fonts-CDN-Abhängigkeit. `.icon` in index.css überschreibt die feste
 * 24px-Vorgabe der Bibliothek, damit Icons mit der Schriftgröße skalieren. */
export function Icon({ name, className = "" }: { name: string; className?: string }) {
  return (
    <span className={`material-symbols-outlined icon${className ? ` ${className}` : ""}`} aria-hidden="true">
      {name}
    </span>
  );
}
