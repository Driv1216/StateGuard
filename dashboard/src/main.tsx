import { createRoot } from "react-dom/client";
import { BrowserRouter, HashRouter } from "react-router-dom";

import { RECORDED } from "./api/recorded";
import { AppRoutes } from "./app/AppRoutes";
import { DashboardProvider } from "./app/state";
import "./styles/global.css";

// A static host cannot answer deep links, so the recorded demo keeps its route in the hash.
const Router = RECORDED ? HashRouter : BrowserRouter;

if (RECORDED && !window.location.hash) window.location.hash = "/explorer";

createRoot(document.getElementById("root")!).render(
  <Router>
    <DashboardProvider>
      <AppRoutes />
    </DashboardProvider>
  </Router>,
);
