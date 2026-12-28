import { useMemo, useState } from "react";

import { useDashboardActions, useDashboardState, useReadDisabled, useServerActionDisabled } from "../../app/state";
import type { Finding, FullRun, JsonRecord, RunCheck } from "../../api/contracts";
import { Button, DefinitionList, Dialog, EvidenceBadge, Field, PageHeader, Panel, StateMessage, StatusBadge, formatLocation, runLabel, words } from "../../components/ui";

export function FindingsPage() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const readDisabled = useReadDisabled();
  const [openFinding, setOpenFinding] = useState<Finding | null>(null);
  const report = state.selectedReport;
  const checks = useMemo(() => new Map(report?.checks.map((check) => [check.check_id, check])), [report]);
  const openDetail = (finding: Finding) => {
    setOpenFinding(finding);
    if (report && !state.fullRuns[report.run_id]) void actions.loadFullRun(report.run_id);
  };
  return (
    <div className="page">
      <PageHeader title="Findings">
        What a run turned up, with the evidence behind it. Only a failure seen in your running app is marked red.
      </PageHeader>
      <Panel className="run-toolbar">
        <Field label="Recorded run"><select disabled={readDisabled || state.runs.length === 0} value={state.selectedRunId ?? ""} onChange={(event) => void actions.selectRun(event.target.value)}><option value="" disabled>{state.runs.length ? "Select a run" : "No runs yet"}</option>{state.runs.map((run) => <option key={run.run_id} value={run.run_id}>{runLabel(run)}</option>)}</select></Field>
      </Panel>
      {state.verificationPending && !report ? <StateMessage kind="blocked" title="Findings unavailable during verification">Results appear when the run finishes.</StateMessage> : null}
      {!report ? <StateMessage title="No run to show">Run verification in the Failure Lab, or choose a recorded run.</StateMessage> : report.findings.length === 0 ? <StateMessage title="This run has no findings">That is not the same as a pass. The Failure Lab lists the exact result of every check.</StateMessage> : <div className="findings-list">
        {report.findings.map((finding) => {
          const check = checks.get(finding.check_id);
          return <article className={`finding-row ${finding.critical ? "finding-critical" : ""}`} key={finding.occurrence_id}>
            <span className="check-id">{check?.scenario_id ?? "Check"}</span>
            <div className="finding-main"><h2>{check ? words(check.reason) : words(finding.kind)}</h2><p>{check ? `Expected: ${check.expected_invariant}` : "The details of this check are unavailable."}</p></div>
            <div className="check-result"><StatusBadge value={check?.result ?? finding.kind} />{check ? <EvidenceBadge value={check.evidence_tier} /> : null}</div>
            <Button variant="quiet" disabled={state.verificationPending && !state.fullRuns[report.run_id]} onClick={() => openDetail(finding)}>See evidence</Button>
          </article>;
        })}
      </div>}
      {openFinding && report ? <FindingDialog finding={openFinding} check={checks.get(openFinding.check_id)} fullRun={state.fullRuns[report.run_id]} onClose={() => setOpenFinding(null)} /> : null}
    </div>
  );
}

interface RuntimeRequestItem {
  request_id?: string;
  role?: string;
  ordinal?: number;
  http_status_code?: number | null;
  customer?: {
    entered_count?: number;
    returned_normally_count?: number;
  } | null;
}

function SafeRuntimeEvidenceView({ runtimeEvidence }: { runtimeEvidence?: JsonRecord }) {
  if (!runtimeEvidence) return <p className="muted">No runtime evidence recorded for this check.</p>;
  const requests = (Array.isArray(runtimeEvidence.requests) ? runtimeEvidence.requests : []) as RuntimeRequestItem[];
  return (
    <div className="safe-runtime-view">
      {requests.length > 0 ? (
        <div className="request-evidence-table-container">
          <table className="request-evidence-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Role</th>
                <th>HTTP status</th>
                <th>Fulfilment started</th>
                <th>Fulfilment finished</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((req, idx) => (
                <tr key={req.request_id ?? idx}>
                  <td><code>{(req.ordinal ?? idx) + 1}</code></td>
                  <td><strong>{words(String(req.role ?? ""))}</strong></td>
                  <td>{req.http_status_code ?? "No response"}</td>
                  <td>{req.customer?.entered_count ?? "Not recorded"}</td>
                  <td>{req.customer?.returned_normally_count ?? "Not recorded"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <details className="full-evidence-details">
        <summary>All recorded evidence</summary>
        <pre>{JSON.stringify(runtimeEvidence, null, 2)}</pre>
      </details>
    </div>
  );
}

function SafeGroundingEvidenceView({ grounding }: { grounding?: JsonRecord | null }) {
  if (!grounding) return <p className="muted">This check was not compared with a Razorpay Test Mode payment.</p>;
  return <div>
    <p><strong>Matched a Test Mode payment</strong></p>
    <p className="muted">A captured payment and its paid order were fetched from Razorpay and shaped the SG-01 test. This is not evidence that Razorpay delivered a webhook.</p>
    <details className="full-evidence-details">
      <summary>Payment fingerprints</summary>
      <pre>{JSON.stringify(grounding, null, 2)}</pre>
    </details>
  </div>;
}

export function isRemediationEligible(finding: Finding, check?: RunCheck): boolean {
  return finding.critical && check?.result === "VERIFIED FAIL";
}

function FindingDialog({ finding, check, fullRun, onClose }: { finding: Finding; check?: RunCheck; fullRun?: FullRun; onClose(): void }) {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const [copied, setCopied] = useState(false);
  const fullCheck = fullRun?.checks.find((item) => item.check_id === finding.check_id);
  const rules = fullRun?.authority.razorpay_rules?.referenced_rules.filter((rule) => check?.razorpay_rule_ids.includes(rule.rule_id)) ?? [];
  const assistance = state.remediation[finding.occurrence_id];
  const comparison = state.comparisons[finding.occurrence_id];
  const eligible = isRemediationEligible(finding, check);
  return <Dialog title="Finding evidence" onClose={onClose}>
    {!check ? <StateMessage kind="error" title="Check unavailable">This finding does not match a check in the selected run.</StateMessage> : <>
      <p className="finding-lead">{words(check.reason)}</p>
      <div className="check-result"><StatusBadge value={check.result} /><EvidenceBadge value={check.evidence_tier} /></div>
      <DefinitionList items={[["Expected", check.expected_invariant], ["Check", `${check.scenario_id}, ${words(check.assertion_key).toLowerCase()}`], ["Rule tested", `${words(check.invariant_id)}, version ${check.invariant_version}`], ["Applies", words(check.applicability.state)], ["Check ID", <code>{check.check_id}</code>]]} />
      <div className="evidence-sections">
        <section><h3>Code involved</h3>{check.source_references.length ? <ul>{check.source_references.map((source, index) => <li key={`${source.symbol_id}-${index}`}><code>{source.symbol_id}</code> {formatLocation(source.source_location)}</li>)}</ul> : <p className="muted">No source references recorded.</p>}</section>
        <section><h3>What ran</h3>{!fullRun ? <StateMessage kind="loading" title="Loading the evidence">The full record is only fetched when you open a finding.</StateMessage> : <SafeRuntimeEvidenceView runtimeEvidence={fullCheck?.runtime_evidence} />}</section>
        <section><h3>Razorpay Test Mode comparison</h3>{!fullRun ? <p className="muted">Loading…</p> : <SafeGroundingEvidenceView grounding={fullCheck?.grounding} />}</section>
        <section><h3>Razorpay rules behind this check</h3>{!fullRun ? <p className="muted">Loading…</p> : rules.length ? <ul className="rule-list">{rules.map((rule) => <li key={rule.rule_id}><strong>{rule.rule_id}</strong><p>{rule.fact}</p><a href={rule.source_url} target="_blank" rel="noreferrer">Razorpay documentation</a><small>Verified {rule.verified_on}</small></li>)}</ul> : <p className="muted">This check does not rely on a Razorpay rule.</p>}</section>
        <section><h3>Graph references</h3>{check.graph_node_ids.length || check.graph_edge_ids.length ? <><p>Nodes: {check.graph_node_ids.join(", ") || "None"}</p><p>Edges: {check.graph_edge_ids.join(", ") || "None"}</p></> : <p className="muted">No graph references recorded.</p>}</section>
        <section><h3>Policy in force</h3><details className="full-evidence-details"><summary>Recorded policy</summary><pre>{JSON.stringify(check.policy_authority, null, 2)}</pre></details></section>
      </div>
      <div className="remediation-workflow">
        <section>
          <h3>Explain it and suggest a fix</h3>
          {!eligible ? <StateMessage title="Not available for this finding">Only a verified failure can be explained by a model.</StateMessage> : !assistance ? <><p className="muted">A model explains this failure using the recorded evidence. If your code has not changed since the run, it can also draft a patch. Nothing it says counts as a result.</p><Button disabled={disabled} onClick={() => void actions.requestRemediation(fullRun?.run_id ?? state.selectedRunId ?? "", finding.occurrence_id)}>Explain this failure</Button></> : <div className="assistance-result">
            <StateMessage kind={assistance.mode === "CURRENT_SOURCE_REMEDIATION" ? "loading" : "blocked"} title={words(assistance.mode)}>{assistance.mode_label}</StateMessage>
            {assistance.drift.length ? <><h4>What changed since the run</h4><ul>{assistance.drift.map((item, index) => <li key={`${item.dimension}-${index}`}>{words(item.dimension)}: {item.blocking ? "this blocks a patch" : "for information only"}</li>)}</ul></> : <p className="muted">Nothing that matters to this finding has changed since the run.</p>}
            <h4>Explanation</h4>
            <p>{assistance.causal_summary}</p>
            <ul>{assistance.grounded_claims.map((claim, index) => <li key={`${claim.text}-${index}`}>{claim.text}<small>References: {claim.references.join(", ")}</small></li>)}</ul>
            <h4>Suggested fix</h4>
            <StatusBadge value={assistance.proposal_state} />
            {assistance.remediation_rationale ? <p>{assistance.remediation_rationale}</p> : null}
            {assistance.limitations.length ? <ul>{assistance.limitations.map((item) => <li key={item}>{item}</li>)}</ul> : null}
            {assistance.patch ? <div className="patch-preview"><div className="patch-preview-header"><strong className="patch-warning-label">AI-generated, not verified</strong><span className="patch-subtitle">No file was changed</span></div><pre>{assistance.patch.diff}</pre><p className="patch-instructions">Review this diff and apply it yourself in your editor.</p><Button variant="quiet" onClick={() => { void navigator.clipboard.writeText(assistance.patch?.diff ?? ""); setCopied(true); }}>{copied ? "Copied" : "Copy diff"}</Button></div> : null}
          </div>}
        </section>
        {eligible && assistance ? <section className="reverify-section"><h3>Test your fix</h3><p className="muted">After you change the code, run the checks again. StateGuard compares this exact check before and after.</p><Button variant="primary" disabled={disabled} onClick={() => void actions.reverifyFinding(fullRun?.run_id ?? state.selectedRunId ?? "", finding.occurrence_id)}>Test the current code</Button>{comparison ? <div className="comparison-card">{comparison.outcome === "PROVEN_RESOLVED" ? <div className="reverification-banner reverification-resolved"><div className="reverification-status-row"><StatusBadge value="VERIFIED FAIL" /><span>to</span><StatusBadge value="VERIFIED PASS" /></div><p><strong>Proven resolved.</strong> The same check failed before and passes on the current code.</p>{comparison.current_check_id ? <p className="muted">Check ID: <code>{comparison.current_check_id}</code></p> : null}<details className="check-key-details"><summary>Check key</summary><code>{comparison.check_key}</code></details></div> : <div className="reverification-banner reverification-unresolved"><div className="reverification-status-row"><StatusBadge value={comparison.outcome} /></div><p>{comparison.current_check_id ? `Check ID: ${comparison.current_check_id}` : "The new run does not contain this exact check, so StateGuard cannot say whether it is fixed."}</p><details className="check-key-details"><summary>Check key</summary><code>{comparison.check_key}</code></details></div>}</div> : null}</section> : null}
      </div>
    </>}
  </Dialog>;
}
