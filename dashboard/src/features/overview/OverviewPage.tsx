import { Link } from "react-router-dom";

import { useDashboardActions, useDashboardState, useServerActionDisabled } from "../../app/state";
import type { RunSummary } from "../../api/contracts";
import { Button, DefinitionList, Fingerprint, PageHeader, Panel, StateMessage, StatusBadge, formatDate, words } from "../../components/ui";

const RESULTS = [
  ["verified_fail", "VERIFIED FAIL"],
  ["static_warning", "STATIC WARNING"],
  ["unverified", "UNVERIFIED"],
  ["needs_input", "NEEDS INPUT"],
  ["verified_pass", "VERIFIED PASS"],
  ["not_applicable", "NOT APPLICABLE"],
] as const;

/** Says what the run proved. Anything unproven keeps it from sounding like a pass. */
export function runHeadline(summary: RunSummary): string {
  const failed = summary.verified_fail;
  if (failed) return `${failed} payment ${failed === 1 ? "check" : "checks"} failed.`;
  const open = summary.unverified + summary.needs_input + summary.static_warning;
  if (open) return `No proven failure, but ${open} ${open === 1 ? "check is" : "checks are"} still open.`;
  if (summary.verified_pass) return `All ${summary.verified_pass} checks that apply passed.`;
  return "This run proved nothing yet.";
}

export function OverviewPage() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const report = state.selectedReport;
  const failures = report?.checks.filter((check) => check.result === "VERIFIED FAIL") ?? [];
  const steps = [
    { done: state.analysis !== null, title: "Read the code", text: "Finds the webhook, the callback and the path to delivery. Opening this page never does it for you.", action: <Button variant="primary" disabled={disabled} onClick={() => void actions.analyze()}>Analyze</Button> },
    { done: state.analysis?.semantics.matching_artifact_current ?? false, title: "Confirm what delivery means", text: "Choose the function that delivers the order, and your payment policy. AI suggestions count for nothing until you confirm.", action: <Link className="button" to="/setup">Open setup</Link> },
    { done: state.runtime !== null, title: "Check the app can run", text: "Shows what StateGuard can really start and watch, not just what is configured.", action: <Button disabled={disabled} onClick={() => void actions.assessRuntime()}>Assess runtime</Button> },
    { done: report !== null, title: "Test it", text: "Runs in the background with live progress. You can cancel at any time.", action: <Link className="button" to="/failure-lab">Open Failure Lab</Link> },
  ];
  return (
    <div className="page">
      <PageHeader title={report ? runHeadline(report.summary) : state.loading ? "Loading the latest run" : "No payments tested yet."}>
        {report ? `Run finished ${formatDate(report.completed_at)}. These are recorded results. They do not change when your code does, so run the checks again after a fix.` : "Follow the four steps below to run your first check."}
      </PageHeader>

      {state.verificationPending ? <StateMessage kind="blocked" title="Verification is running">You can still read recorded results. Changes are disabled until it finishes.</StateMessage> : null}

      {report ? <ResultBar summary={report.summary} /> : null}

      <div className="overview-columns">
        {report ? <section>
          <h2>{failures.length ? "What broke" : "What was tested"}</h2>
          {failures.length ? <ul className="failure-list">
            {failures.map((check) => <li key={check.check_id}><strong>{words(check.reason)}</strong><span>{check.scenario_id} expects: {check.expected_invariant}</span></li>)}
          </ul> : <p className="muted">Every result, including checks that did not apply, is listed in the Failure Lab.</p>}
          <div className="button-row">
            {failures.length ? <Link className="button button-primary" to="/explorer">See the shortest failure</Link> : null}
            {failures.length ? <Link className="button" to="/findings">Review findings</Link> : null}
            <Link className="button" to="/failure-lab">See every check</Link>
          </div>
        </section> : null}
        <section>
          <h2>{report ? "Test it again" : "Get started"}</h2>
          <ol className="next-steps">
            {steps.map((step) => <li key={step.title} className={step.done ? "done" : undefined}>
              <div><strong>{step.title}{step.done ? <span className="step-done">Done</span> : null}</strong><p>{step.text}</p></div>
              {step.action}
            </li>)}
          </ol>
        </section>
      </div>

      <Panel title="Project details" className="project-details">
        <section>
          <h3>Project</h3>
          {state.project ? <DefinitionList items={[
            ["App", <code>{state.project.configured_app_target}</code>],
            ["Runtime mode", words(state.project.runtime_mode)],
            ["Runtime check", state.runtime ? words(state.runtime.lifecycle) : "Not assessed in this session"],
            ["Process owner", state.runtime ? words(state.runtime.ownership) : "Not assessed"],
            ["Config version", `v${state.project.config_schema_version}`],
            ["Project ID", <code>{state.project.project_id}</code>],
          ]} /> : <StateMessage kind="loading" title="Loading project">Reading the project setup.</StateMessage>}
        </section>
        <section>
          <h3>Delivery function</h3>
          {state.semantics?.recorded ? <>
            <DefinitionList items={[
              ["Status", <StatusBadge value={state.semantics.state ?? "UNMAPPED"} />],
              ["Chosen by", state.semantics.basis ? words(state.semantics.basis) : null],
              ["Recorded", formatDate(state.semantics.recorded_at)],
              ["Function ID", state.semantics.selected_symbol_id ? <Fingerprint value={state.semantics.selected_symbol_id} /> : "None selected"],
              ["Code coverage", state.semantics.bundle_completeness ? words(state.semantics.bundle_completeness.replace("BUNDLE_", "")) : null],
            ]} />
            <p className="muted">{state.analysis
              ? state.analysis.semantics.matching_artifact_current ? "Matches the current code." : "The code has changed since this was confirmed."
              : "Not compared with the current code. Analyze to check."}</p>
          </> : <StateMessage title="Not chosen yet">Analyze the project, then choose the delivery function in Project Setup.</StateMessage>}
        </section>
        <section>
          <h3>Current code</h3>
          {state.analysis ? <DefinitionList items={[
            ["Analyzed", formatDate(state.analysis.generated_at)],
            ["Files", state.analysis.indexed_file_count],
            ["Symbols found", state.analysis.indexed_symbol_count],
            ["Source", words(state.analysis.source_completeness)],
            ["Graph", words(state.analysis.graph_completeness)],
            ["Source fingerprint", <Fingerprint value={state.analysis.project_source_fingerprint} />],
            ["Graph fingerprint", <Fingerprint value={state.analysis.graph_fingerprint} />],
          ]} /> : <StateMessage title="Not analyzed in this session">Choose Analyze to read the code as it is now.</StateMessage>}
        </section>
      </Panel>
    </div>
  );
}

function ResultBar({ summary }: { summary: RunSummary }) {
  const present = RESULTS.filter(([key]) => summary[key] > 0);
  return <div className="result-bar">
    <div className="result-track" aria-hidden="true">{present.map(([key]) => <span key={key} className={`result-${key}`} style={{ flexGrow: summary[key] }} />)}</div>
    <ul>{present.map(([key, label]) => <li key={key}><i className={`result-${key}`} aria-hidden="true" /><strong>{summary[key]}</strong> {words(label).toLowerCase()}</li>)}</ul>
    {summary.evidence_tiers.e3_dynamic_verified + summary.evidence_tiers.e4_razorpay_grounded > 0 ? <p className="muted">{summary.evidence_tiers.e3_dynamic_verified + summary.evidence_tiers.e4_razorpay_grounded} of these were seen happening in the running app{summary.evidence_tiers.e4_razorpay_grounded ? `, and ${summary.evidence_tiers.e4_razorpay_grounded} also matched a real Test Mode payment` : ""}.</p> : null}
  </div>;
}
