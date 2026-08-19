import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { SpielerPage } from "./pages/SpielerPage";
import { KaderPage } from "./pages/KaderPage";
import { SpieltagPage } from "./pages/SpieltagPage";
import { NeulingePage } from "./pages/NeulingePage";
import { VereinePage } from "./pages/VereinePage";
import { MeldungenPage } from "./pages/MeldungenPage";
import { DatenpflegePage } from "./pages/DatenpflegePage";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Navigate to="/spieler" replace />} />
        <Route path="/spieler" element={<SpielerPage />} />
        <Route path="/kader" element={<KaderPage />} />
        <Route path="/spieltag" element={<SpieltagPage />} />
        <Route path="/neulinge" element={<NeulingePage />} />
        <Route path="/vereine" element={<VereinePage />} />
        <Route path="/meldungen" element={<MeldungenPage />} />
        <Route path="/datenpflege" element={<DatenpflegePage />} />
      </Route>
    </Routes>
  );
}
