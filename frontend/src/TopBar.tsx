import { Icon } from "./Icon";
import { useTheme } from "./theme";

export function TopBar({
  title, onToggleSidebar,
}: {
  title: string;
  onToggleSidebar: () => void;
}) {
  const { theme, toggle } = useTheme();
  return (
    <header className="topbar">
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-3)" }}>
        <button className="btn-ghost" onClick={onToggleSidebar} aria-label="Seitenleiste ein-/ausklappen">
          <Icon name="menu" />
        </button>
        <h2>{title}</h2>
      </div>
      <div className="topbar-actions">
        <button className="btn-ghost" onClick={toggle} aria-label="Theme umschalten" title={`Theme: ${theme}`}>
          <Icon name={theme === "dark" ? "dark_mode" : theme === "light" ? "light_mode" : "brightness_auto"} />
        </button>
      </div>
    </header>
  );
}
