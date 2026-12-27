import { useEffect, useState } from "react";

import { useDashboardActions, useDashboardState, useReadDisabled, useServerActionDisabled } from "../../app/state";
import type { ExplorationRun, SequenceTrial } from "../../api/contracts";
import { JobPanel } from "../../components/JobPanel";
import { Button, Field, PageHeader, Panel, StateMessage, StatusBadge, formatDate } from "../../components/ui";
import { Replay, StepChain } from "../replay/Replay";
import { stepLabel, verdictSentence } from "../replay/model";

const OUTCOMES: Record<ExplorationRun["outcome"], string> = {
  COUNTEREXAMPLE_FOUND: "Broken",
  NO_FAILURE_FOUND: "No failure found",
  INCOMPLETE: "Incomplete",
};
const STOPPED: Record<string, string> = {
  BUDGET_EXHAUSTED: "The time budget ran out",
  CANCELLED: "It was cancelled",
  BASELINE_UNPROVEN: "A normal payment could not be proven to work",
  ALL_SEQUENCES_TRIED: "Some sequences could not be proven either way",
};
const EXCLUSIONS: Record<string, string> = {
  NO_CHECKOUT_CALLBACK: "no checkout callback reaches the fulfilment function",
  CHECKOUT_CALLBACK_UNRESOLVED: "StateGuard could not tell how the checkout callback reaches the fulfilment function, so callback bugs are not covered",
  CRASH_RECOVERY_UNDECLARED: "confirm how crashed payments recover in Project Setup",
  CRASH_RECOVERY_IS_SEPARATE: "crashed payments recover outside webhook redelivery",
  WORKER_DEPLOYMENT_UNDECLARED: "confirm how many workers run in Project Setup",
  SINGLE_WORKER_DEPLOYMENT: "this merchant runs a single worker",
};

export function ExplorerPage() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const readDisabled = useReadDisabled();
  const [depth, setDepth] = useState(3);
  const [budget, setBudget] = useState(180);
  const [keepGoing, setKeepGoing] = useState(false);
  const { loading, explorations, exploration } = state;

  useEffect(() => {
    if (!loading && explorations === null) void actions.loadExplorations();
  }, [loading, explorations, actions]);

  return <div className="page">
    <PageHeader eyebrow="Shortest-first search" title="Sequence Explorer">
      Tries every order of webhooks, callbacks, retries, crashes and overlaps up to the depth you choose. The first failure it finds is the shortest one.
    </PageHeader>
    <Panel>
      <form className="explore-form" onSubmit={(event) => {
        event.preventDefault();
        void actions.startExploration({ max_depth: depth, budget_seconds: budget, keep_going: keepGoing });
      }}>
        <Field label="Depth (deliveries per payment)"><select value={depth} onChange={(event) => setDepth(Number(event.target.value))}>{[1, 2, 3, 4, 5, 6].map((value) => <option key={value} value={value}>{value}</option>)}</select></Field>
        <Field label="Time budget (seconds)"><input type="number" min={1} max={3600} required value={budget} onChange={(event) => setBudget(Number(event.target.value))} /></Field>
        <label className="check-field"><input type="checkbox" checked={keepGoing} onChange={(event) => setKeepGoing(event.target.checked)} />Keep going after the first failure</label>
        <Button variant="primary" type="submit" disabled={disabled}>Explore</Button>
      </form>
    </Panel>
    <JobPanel kind="EXPLORE" />
    {explorations?.length ? <Panel className="run-toolbar">
      <div><p className="eyebrow">Recorded exploration</p><strong>{exploration ? formatDate(exploration.completed_at) : "None selected"}</strong></div>
      <label><span>History</span><select disabled={readDisabled} value={exploration?.run_id ?? ""} onChange={(event) => void actions.selectExploration(event.target.value)}>
        <option value="" disabled>Select an exploration</option>
        {explorations.map((item) => <option key={item.run_id} value={item.run_id}>{formatDate(item.completed_at)} · {OUTCOMES[item.outcome]} · {item.tried_count} of {item.planned_count} sequences</option>)}
      </select></label>
    </Panel> : null}
    {explorations?.length === 0 && state.job?.state !== "RUNNING" ? <StateMessage title="No explorations yet">Confirm the fulfilment function and payment policy in Project Setup, then choose Explore.</StateMessage> : null}
    {exploration ? <ExplorationResult key={exploration.run_id} run={exploration} /> : null}
  </div>;
}

function ExplorationResult({ run }: { run: ExplorationRun }) {
  const sources = useDashboardState().explorationSources;
  const [ordinal, setOrdinal] = useState(run.counterexamples[0]?.trial_ordinal ?? run.trials.at(-1)?.ordinal ?? 0);
  const trial = run.trials.find((item) => item.ordinal === ordinal);
  const counterexample = run.counterexamples.find((item) => item.trial_ordinal === ordinal);
  return <>
    <Outcome run={run} />
    {run.counterexamples.length > 1 ? <div className="button-row counterexample-tabs">{run.counterexamples.map((item) => <Button key={item.trial_ordinal} aria-pressed={item.trial_ordinal === ordinal} onClick={() => setOrdinal(item.trial_ordinal)}>
      {item.violation === "LOST_VALUE" ? "Value lost" : "Value duplicated"}
    </Button>)}</div> : null}
    {trial ? <Panel eyebrow={counterexample ? (counterexample.shortest_proven ? "Shortest failing sequence" : "Failing sequence") : `Sequence ${trial.ordinal}`}>
      <StepChain steps={trial.steps} />
      <Replay key={trial.ordinal} trial={trial} excerpts={sources?.run_id === run.run_id ? sources.excerpts : []} />
    </Panel> : null}
    <TrialList trials={run.trials} selected={ordinal} onSelect={setOrdinal} />
  </>;
}

function Outcome({ run }: { run: ExplorationRun }) {
  const first = run.trials.find((item) => item.ordinal === run.counterexamples[0]?.trial_ordinal);
  const missed = run.trials.filter((item) => item.state === "NOT_REALIZED").length;
  const unproven = run.trials.filter((item) => item.state === "UNVERIFIED").length;
  return <Panel className={`exploration-outcome outcome-${run.outcome.toLowerCase()}`}>
    <h2>{first
      ? verdictSentence(first)
      : run.outcome === "NO_FAILURE_FOUND"
        ? `No failure in any sequence up to ${run.max_depth} deliveries.`
        : `Incomplete. ${STOPPED[run.stop_reason] ?? "The search stopped early"}, so this is not a pass.`}</h2>
    <p className="muted">
      Tried {run.trials.length} of {run.planned_count} sequences against <code>{run.target.webhook_path}</code>
      {run.target.callback_path ? <> and <code>{run.target.callback_path}</code></> : null}, watching <code>{run.target.customer_value_name}</code>.
      {missed ? ` In ${missed}, the planned fault had nothing to act on.` : ""}
      {unproven ? ` ${unproven} could not be proven.` : ""}
    </p>
    {run.excluded_steps.length ? <ul className="muted">{run.excluded_steps.map((item) => <li key={item.step}>{stepLabel(item.step)} was left out: {EXCLUSIONS[item.reason] ?? item.reason}.</li>)}</ul> : null}
    {run.unexplored_webhook_paths.length ? <p className="muted">Not explored: {run.unexplored_webhook_paths.join(", ")}</p> : null}
  </Panel>;
}

function TrialList({ trials, selected, onSelect }: { trials: SequenceTrial[]; selected: number; onSelect(ordinal: number): void }) {
  return <Panel eyebrow="Every sequence tried" title={`${trials.length} sequences, shortest first`}>
    <ol className="trial-list">{trials.map((trial) => <li key={trial.ordinal}>
      <button aria-pressed={trial.ordinal === selected} onClick={() => onSelect(trial.ordinal)}>
        <span>{trial.ordinal}</span>
        <strong>{trial.steps.map(stepLabel).join(" → ")}</strong>
        <StatusBadge value={trial.state === "NOT_REALIZED" ? "NOT REACHED" : trial.result} />
      </button>
    </li>)}</ol>
  </Panel>;
}
