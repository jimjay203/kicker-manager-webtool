import { NavLink } from "react-router-dom";
import { Icon } from "./Icon";

const NAV = [
  { to: "/spieler", label: "Spieler", icon: "sports_soccer" },
  { to: "/kader", label: "Kader", icon: "checklist" },
  { to: "/spieltag", label: "Spieltag", icon: "event" },
  { to: "/neulinge", label: "Neulinge", icon: "trending_up" },
  { to: "/vereine", label: "Vereine", icon: "shield" },
  { to: "/meldungen", label: "Meldungen", icon: "inbox" },
  { to: "/datenpflege", label: "Datenpflege", icon: "sync" },
];

export function Sidebar({ collapsed }: { collapsed: boolean }) {
  return (
    <nav className="sidebar">
      <div className="brand-row">
        <span className="brand-mark">K</span>
        {!collapsed && <span className="brand-label">Kaderplanung</span>}
      </div>
      {NAV.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}
          title={item.label}
        >
          <Icon name={item.icon} />
          {!collapsed && <span>{item.label}</span>}
        </NavLink>
      ))}
    </nav>
  );
}
