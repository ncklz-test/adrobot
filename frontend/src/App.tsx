import { useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router";
import { type AppConfig, errorMessage, getConfig } from "./api";
import { CampaignEditor } from "./pages/CampaignEditor";
import { Campaigns } from "./pages/Campaigns";
import { CreateCampaign } from "./pages/CreateCampaign";

export function App() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);

  useEffect(() => {
    getConfig().then(setConfig, (err: unknown) => setConfigError(errorMessage(err)));
  }, []);

  return (
    <>
      <header className="topbar">
        <span className="brand">Adrobot</span>
        <nav>
          <NavLink to="/" end>
            New campaign
          </NavLink>
          <NavLink to="/campaigns">Campaigns</NavLink>
        </nav>
      </header>
      {config && !config.keitaro_configured && (
        <div className="banner" role="alert">
          Keitaro is not configured: set KEITARO_URL and KEITARO_API_KEY in .env and restart the
          backend.
        </div>
      )}
      {configError && (
        <div className="banner" role="alert">
          Cannot load the backend config: {configError}
        </div>
      )}
      <main>
        <Routes>
          <Route path="/" element={<CreateCampaign />} />
          <Route path="/campaigns" element={<Campaigns />} />
          <Route path="/campaigns/:id" element={<CampaignEditor />} />
          <Route path="*" element={<p className="muted">Page not found.</p>} />
        </Routes>
      </main>
    </>
  );
}
