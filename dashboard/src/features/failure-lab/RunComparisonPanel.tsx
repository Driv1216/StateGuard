import { useDashboardActions, useDashboardState, useReadDisabled } from "../../app/state";
import type { CheckChange, CheckChangeKind } from "../../api/contracts";
import { Field, StatusBadge, runLabel, words } from "../../components/ui";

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
  const selected = runs.find((run) => run.run_id === selectedRunId);
  // Against a later run, a bug that was since fixed would read as a new failure.
  const others = runs.filter((run) => selected && run.completed_at < selected.completed_at);
  if (!selectedRunId || others.length === 0) return null;
  const unchanged = runComparison?.changes.filter((item) => item.change === "UNCHANGED").length ?? 0;
  return <>
    <Field label="Compare with an earlier run"><select disabled={disabled} value={runComparison?.base_run_id ?? ""} onChange={(event) => void actions.compareRuns(event.target.value || null)}>
      <option value="">No comparison</option>
      {others.map((run) => <option key={run.run_id} value={run.run_id}>{runLabel(run)}</option>)}
    </select></Field>
    {runComparison ? <div className="run-changes">
      {GROUPS.map(([kind, title]) => <ChangeGroup key={kind} title={title} changes={runComparison.changes.filter((item) => item.change === kind)} />)}
      <p className="muted">{unchanged} {unchanged === 1 ? "check is" : "checks are"} unchanged. Only checks with the same exact key are compared.</p>
    </div> : null}
  </>;
}

function ChangeGroup({ title, changes }: { title: string; changes: CheckChange[] }) {
  if (changes.length === 0) return null;
  return <section><h3>{title} ({changes.length})</h3><ul>{changes.map((item) => <li key={item.check_key}>
    <strong>{item.scenario_id}</strong><span>{words(item.assertion_key)}</span>
    <span className="change-states"><StatusBadge value={item.before ?? "NOT IN RUN"} /><span>to</span><StatusBadge value={item.after ?? "NOT IN RUN"} /></span>
  </li>)}</ul></section>;
}
