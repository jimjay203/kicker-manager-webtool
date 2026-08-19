import { Outlet, useLocation } from "react-router-dom";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { useSidebarCollapsed } from "./sidebarCollapsed";

const TITEL: Record<string, string> = {
  "/spieler": "Spieler",
  "/kader": "Kader",
  "/spieltag": "Spieltag",
  "/neulinge": "Neulinge",
  "/vereine": "Vereine",
  "/meldungen": "Meldungen",
  "/datenpflege": "Datenpflege",
};

export function Layout() {
  const { collapsed, toggle } = useSidebarCollapsed();
  const location = useLocation();
  const title = TITEL[location.pathname] ?? "Kaderplanung";

  return (
    <div className={`shell${collapsed ? " collapsed" : ""}`}>
      <Sidebar collapsed={collapsed} />
      <div className="main-area">
        <TopBar title={title} onToggleSidebar={toggle} />
        <div className="content">
          <Outlet />
        </div>
      </div>
    </div>
  );
}
