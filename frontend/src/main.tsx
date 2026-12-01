import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import "./styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root element");

// No <StrictMode>: its dev-mode double effects send GET /api/campaigns (a Keitaro call) twice.
createRoot(root).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>,
);
