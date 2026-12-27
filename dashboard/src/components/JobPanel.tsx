import { jobTitle, useDashboardActions, useDashboardState } from "../app/state";
import type { JobEvent, JobProgress } from "../api/contracts";
import { stepLabel } from "../features/replay/model";
import { Button, Panel, StatusBadge } from "./ui";

const SHOWN_RESULTS = 8;
const ENDINGS: Record<string, string> = {
  CANCELLED: "Cancelled.",
  INTERRUPTED: "The StateGuard server stopped before this finished. Nothing from it is counted.",
};

function describe(progress: JobProgress): string {
  if (progress.steps?.length) return progress.steps.map(stepLabel).join(" → ");
  if (progress.scenario_id) {
    return [progress.scenario_id, progress.assertion_key?.replaceAll("_", " ").toLowerCase()]
      .filter(Boolean)
      .join(" · ");
  }
  return progress.kind === "PUBLISHING" ? "Saving the result" : "Preparing the merchant app";
}

function resultLabel(progress: JobProgress): string {
  return progress.reason === "VALUE_FAULT_NOT_REACHED" ? "NOT REACHED" : (progress.result ?? "RECORDED");
}

/** Live progress of the job this project is running, or how the last one ended. */
export function JobPanel({ kind }: { kind: "VERIFY" | "EXPLORE" }) {
  const { job, jobEvents, jobStream } = useDashboardState();
  const actions = useDashboardActions();
  // The page already shows the result of a finished job, and the shell shows an error.
  if (!job || job.state === "SUCCEEDED" || job.state === "FAILED") return null;
  if (job.request.kind !== kind && job.state !== "RUNNING") return null;
  const running = job.state === "RUNNING";
  const reports = jobEvents.filter((item): item is JobEvent & { progress: JobProgress } => item.progress !== null);
  const latest = reports.at(-1)?.progress;
  const finished = reports.filter((item) => item.progress.kind.endsWith("_FINISHED"));
  return <Panel className="job-panel" eyebrow={running ? "Running now" : "Last run"} title={jobTitle(job.request)}>
    <div className="job-head">
      <p>{running ? (latest ? describe(latest) : "Starting") : (ENDINGS[job.state] ?? job.state)}</p>
      {running
        ? <Button disabled={job.cancel_requested} onClick={() => void actions.cancelJob()}>{job.cancel_requested ? "Cancelling…" : "Cancel"}</Button>
        : null}
    </div>
    {latest ? <>
      <progress value={latest.completed} max={Math.max(latest.total, 1)} aria-label={`${jobTitle(job.request)} progress`} />
      <p className="job-count">{latest.completed} of {latest.total}{running && jobStream === "reconnecting" ? " · Reconnecting" : ""}</p>
    </> : null}
    {running && finished.length ? <ol className="job-results">{finished.slice(-SHOWN_RESULTS).reverse().map(({ sequence, progress }) => <li key={sequence}>
      <span>{describe(progress)}</span><StatusBadge value={resultLabel(progress)} />
    </li>)}</ol> : null}
  </Panel>;
}
