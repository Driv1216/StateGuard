import { useDashboardActions, useDashboardState, useReadDisabled } from "../../app/state";
import type { CheckChange, CheckChangeKind } from "../../api/contracts";
import { Panel, StatusBadge, formatDate } from "../../components/ui";

const GROUPS: Array<[CheckChangeKind, string]> = [
  ["NEW_FAILURE", "New failures"],
  ["STILL_FAILING", "Still failing"],
  ["NO_LONGER_PROVEN", "Failed before, not proven fixed"],
  ["RESOLVED", "Resolved"],
  ["OTHER_CHANGE", "Other changes"],
];

export function RunComparisonPanel() {
  const { runs, selectedRunId, runComparison } = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useReadDisabled();
  const others = runs.filter((run) => run.run_id !== selectedRunId);
  if (!selectedRunId || others.length === 0) return null;
  const unchanged = runComparison?.changes.filter((item) => item.change === "UNCHANGED").length ?? 0;
  return <Panel eyebrow="What changed" title="Compare with an earlier run">
    <select aria-label="Run to compare with" disabled={disabled} value={runComparison?.base_run_id ?? ""} onChange={(event) => void actions.compareRuns(event.target.value || null)}>
      <option value="">Choose a run</option>
      {others.map((run) => <option key={run.run_id} value={run.run_id}>{formatDate(run.completed_at)} · {run.summary.verified_fail} failed · {run.summary.verified_pass} passed</option>)}
    </select>
    {runComparison ? <div className="run-changes">
      {GROUPS.map(([kind, title]) => <ChangeGroup key={kind} title={title} changes={runComparison.changes.filter((item) => item.change === kind)} />)}
      <p className="muted">{unchanged} {unchanged === 1 ? "check is" : "checks are"} unchanged. Only checks with the same exact key are compared.</p>
    </div> : null}
  </Panel>;
}

function ChangeGroup({ title, changes }: { title: string; changes: CheckChange[] }) {
  if (changes.length === 0) return null;
  return <section><h3>{title} ({changes.length})</h3><ul>{changes.map((item) => <li key={item.check_key}>
    <strong>{item.scenario_id}</strong><span>{item.assertion_key.replaceAll("_", " ").toLowerCase()}</span>
    <span className="change-states"><StatusBadge value={item.before ?? "NOT IN RUN"} />→<StatusBadge value={item.after ?? "NOT IN RUN"} /></span>
  </li>)}</ul></section>;
}
