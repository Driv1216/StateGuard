import { useState } from "react";

import { useDashboardActions, useDashboardState, useReadDisabled, useServerActionDisabled } from "../../app/state";
import type { ApplicabilityScenario, RunCheck } from "../../api/contracts";
import { JobPanel } from "../../components/JobPanel";
import { Button, Dialog, EvidenceBadge, Field, PageHeader, Panel, StateMessage, StatusBadge, runLabel, words } from "../../components/ui";
import { RunComparisonPanel } from "./RunComparisonPanel";

const catalog = [
  ["SG-01", "Normal capture", "Customer value occurs exactly once at the configured policy threshold."],
  ["SG-02", "Duplicate delivery", "A duplicate webhook adds no second customer-value action."],
  ["SG-03", "Acknowledgement retry", "A modeled retry after an unsuccessful acknowledgement adds no second value action."],
  ["SG-04", "Out-of-order event", "A stale authorized event neither adds value nor regresses merchant state."],
  ["SG-05", "Forged webhook", "Rejected webhook trust prevents protected mutation and customer value."],
  ["SG-06", "Tampered Checkout callback", "Invalid callback trust prevents protected mutation and customer value."],
  ["SG-07", "Webhook without callback", "The webhook outcome remains correct without browser callback completion."],
  ["SG-08", "Late authorisation", "Pre-capture and post-capture value behavior follows confirmed late-payment policy."],
  ["SG-09", "Callback and webhook", "One payment confirmed by both the browser and the webhook delivers value once, in either order."],
  ["SG-10", "Crash during fulfilment", "A webhook redelivered after a crash still delivers the value the customer paid for."],
  ["SG-11", "Duplicate during fulfilment", "A duplicate reaching a second worker mid-fulfilment adds no second value action."],
] as const;

export function FailureLabPage() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const readDisabled = useReadDisabled();
  const [openScenario, setOpenScenario] = useState<string | null>(null);
  const applicabilityByScenario = new Map(state.applicability?.scenarios.map((item) => [item.scenario_id, item]));
  const checksByScenario = new Map<string, RunCheck[]>();
  for (const check of state.selectedReport?.checks ?? []) {
    checksByScenario.set(check.scenario_id, [...(checksByScenario.get(check.scenario_id) ?? []), check]);
  }
  const selectedCatalog = catalog.find(([id]) => id === openScenario);
  return (
    <div className="page">
      <PageHeader title="Failure Lab" actions={<div className="button-row"><Button disabled={disabled} onClick={() => void actions.analyzeApplicability()}>Check what applies</Button><Button variant="primary" disabled={disabled} onClick={() => void actions.runVerification()}>Run verification</Button></div>}>
        {catalog.length} ways a payment can go wrong, each tried against your real app. Checking what applies now never changes a recorded result.
      </PageHeader>
      {state.verificationPending ? <StateMessage kind="blocked" title="Verification is running">Recorded results stay available while it runs.</StateMessage> : null}
      <JobPanel kind="VERIFY" />
      <Panel className="run-toolbar">
        <Field label="Recorded run"><select disabled={readDisabled || state.runs.length === 0} value={state.selectedRunId ?? ""} onChange={(event) => void actions.selectRun(event.target.value)}><option value="" disabled>{state.runs.length ? "Select a run" : "No runs yet"}</option>{state.runs.map((run) => <option key={run.run_id} value={run.run_id}>{runLabel(run)}</option>)}</select></Field>
        <RunComparisonPanel />
      </Panel>
      <div className="check-table" role="table" aria-label="Payment checks">
        <div className="check-row check-head" role="row"><span role="columnheader">Check</span><span role="columnheader">What must hold</span><span role="columnheader">Applies now</span><span role="columnheader">Recorded result</span><span role="columnheader" className="sr-only">Details</span></div>
        {catalog.map(([id, title, description]) => {
          const applicability = applicabilityByScenario.get(id);
          const checks = checksByScenario.get(id) ?? [];
          const failed = checks.some((check) => check.result === "VERIFIED FAIL");
          return <div className={`check-row${failed ? " check-failed" : ""}`} role="row" key={id}>
            <span role="cell" className="check-id">{id}</span>
            <div role="cell" className="check-name"><h2>{title}</h2><p>{description}</p></div>
            <div role="cell" className="check-applies">{applicability ? <><StatusBadge value={applicability.state} />{applicability.instances.length > 1 ? <small>{applicability.instances.length} places</small> : null}</> : <span className="muted">Not checked</span>}</div>
            <div role="cell" className="check-results">{checks.length ? checks.map((check) => <span className="check-result" key={check.check_id}><StatusBadge value={check.result} /><EvidenceBadge value={check.evidence_tier} /></span>) : <span className="muted">No result in this run</span>}</div>
            <div role="cell"><Button variant="quiet" aria-label={`Details of ${id} ${title}`} onClick={() => setOpenScenario(id)}>Details</Button></div>
          </div>;
        })}
      </div>
      {openScenario && selectedCatalog ? <Dialog title={`${selectedCatalog[0]} ${selectedCatalog[1]}`} onClose={() => setOpenScenario(null)}>
        <p>{selectedCatalog[2]}</p>
        <ScenarioDetail applicability={applicabilityByScenario.get(openScenario)} checks={checksByScenario.get(openScenario) ?? []} />
      </Dialog> : null}
    </div>
  );
}

function ScenarioDetail({ applicability, checks }: { applicability?: ApplicabilityScenario; checks: RunCheck[] }) {
  return <div className="scenario-detail">
    <section><h3>Applies now</h3>{applicability ? applicability.instances.map((instance) => <div className="assertion-group" key={instance.instance_id}><StatusBadge value={instance.state} />{instance.assertions.map((assertion) => <div key={assertion.assertion_id}><strong>{words(assertion.key)}</strong><StatusBadge value={assertion.state} /><ul>{assertion.reasons.map((reason, index) => <li key={`${reason.code}-${index}`}>{words(reason.code)}</li>)}</ul></div>)}<code>{instance.instance_id}</code></div>) : <p className="muted">Not checked in this session. Choose Check what applies to compare it with the current code.</p>}</section>
    <section><h3>Recorded result</h3>{checks.length ? checks.map((check) => <div className="assertion-group" key={check.check_id}><span className="check-result"><StatusBadge value={check.result} /><EvidenceBadge value={check.evidence_tier} /></span><strong>{check.expected_invariant}</strong><p>{words(check.reason)}.</p>{String(check.evidence_tier).replaceAll("_", " ") === "E4 RAZORPAY GROUNDED" ? <p><strong>Matched a Test Mode payment.</strong> This is not evidence that Razorpay delivered a webhook.</p> : null}<code>{check.check_id}</code></div>) : <p className="muted">This run has no result for this check.</p>}</section>
  </div>;
}
