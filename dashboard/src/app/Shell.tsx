import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import { RECORDED } from "../api/recorded";
import { jobTitle, useDashboardState } from "./state";

const nav = [
  ["/", "Overview"],
  ["/explorer", "Sequence Explorer"],
  ["/failure-lab", "Failure Lab"],
  ["/findings", "Findings"],
  ["/graph", "Safety Graph"],
  ["/setup", "Project Setup"],
] as const;

export function Shell() {
  const state = useDashboardState();
  const { pathname } = useLocation();
  const menu = useRef<HTMLElement>(null);
  useEffect(() => {
    // On a phone the menu scrolls sideways, so keep the current page in sight.
    const link = menu.current?.querySelector<HTMLElement>(".active");
    if (menu.current && link) menu.current.scrollLeft = link.offsetLeft - menu.current.offsetLeft - 40;
  }, [pathname]);
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <strong>StateGuard</strong>
        </div>
        <nav ref={menu} aria-label="Primary navigation">
          {nav.map(([to, label]) => <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>)}
        </nav>
        {state.verificationPending || state.job?.state === "RUNNING" ? (
          <div className="activity activity-running" role="status">
            {state.job?.state === "RUNNING" ? jobTitle(state.job.request) : "Verification"} running
          </div>
        ) : state.busyAction ? (
          <div className="activity" role="status">{state.busyAction}</div>
        ) : (
          <div className="activity">{RECORDED ? "Read only" : "Running on this machine"}</div>
        )}
      </header>
      {RECORDED ? <p className="recorded-banner">This demo replays real StateGuard runs of a small ticket shop, so nothing runs here. Use the menus of recorded runs to compare the shop with its original bug, after a fix that looked right, and after one that holds. <a href="https://github.com/Driv1216/StateGuard">Run it yourself</a></p> : null}
      <main id="main-content" tabIndex={-1}>
        {state.startupError ? <div className="global-error" role="alert">{state.startupError}</div> : null}
        {state.actionError ? <div className="global-error" role="alert">{state.actionError}</div> : null}
        <Outlet />
      </main>
      <div className="sr-only" aria-live="polite" aria-atomic="true">{state.announcement}</div>
    </div>
  );
}
