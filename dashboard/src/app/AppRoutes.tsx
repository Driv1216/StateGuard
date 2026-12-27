import { Suspense, lazy } from "react";
import { Route, Routes } from "react-router-dom";

import { StateMessage } from "../components/ui";
import { ExplorerPage } from "../features/explorer/ExplorerPage";
import { FailureLabPage } from "../features/failure-lab/FailureLabPage";
import { FindingsPage } from "../features/findings/FindingsPage";
import { OverviewPage } from "../features/overview/OverviewPage";
import { ProjectSetupPage } from "../features/setup/ProjectSetupPage";
import { Shell } from "./Shell";

// The graph library is most of the bundle, and only this page needs it.
const SafetyGraphPage = lazy(() =>
  import("../features/graph/SafetyGraphPage").then((module) => ({ default: module.SafetyGraphPage })),
);

export function AppRoutes() {
  return <Routes>
    <Route element={<Shell />}>
      <Route path="/" element={<OverviewPage />} />
      <Route path="/graph" element={<Suspense fallback={<div className="page"><StateMessage kind="loading" title="Loading">Preparing the graph view.</StateMessage></div>}><SafetyGraphPage /></Suspense>} />
      <Route path="/failure-lab" element={<FailureLabPage />} />
      <Route path="/explorer" element={<ExplorerPage />} />
      <Route path="/findings" element={<FindingsPage />} />
      <Route path="/setup" element={<ProjectSetupPage />} />
    </Route>
  </Routes>;
}
