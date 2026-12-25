import { Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import Channels from "./pages/Channels";
import Clips from "./pages/Clips";
import Jobs from "./pages/Jobs";
import Overview from "./pages/Overview";
import Settings from "./pages/Settings";
import Sources from "./pages/Sources";
import SystemStatus from "./pages/SystemStatus";
import Transcripts from "./pages/Transcripts";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="channels" element={<Channels />} />
        <Route path="sources" element={<Sources />} />
        <Route path="transcripts" element={<Transcripts />} />
        <Route path="clips" element={<Clips />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="settings" element={<Settings />} />
        <Route path="status" element={<SystemStatus />} />
        <Route
          path="*"
          element={<p className="text-sm text-slate-400">Page not found.</p>}
        />
      </Route>
    </Routes>
  );
}
