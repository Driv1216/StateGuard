import type { JobEvent } from "./contracts";

export type StreamState = "connecting" | "live" | "reconnecting";

interface JobStreamHandlers {
  onEvent(event: JobEvent): void;
  onState(state: StreamState): void;
  /** The browser has given up, so the job must be read again by hand. */
  onLost(): void;
}

function parseEvent(data: string): JobEvent | null {
  try {
    const value = JSON.parse(data) as Partial<JobEvent>;
    return typeof value.sequence === "number" && typeof value.state === "string"
      ? (value as JobEvent)
      : null;
  } catch {
    return null;
  }
}

/**
 * Follow a job until it ends. After a dropped connection the browser reconnects by
 * itself and sends Last-Event-ID, so the server continues from the next event.
 */
export function followJob(jobId: string, handlers: JobStreamHandlers): () => void {
  const source = new EventSource(`/api/v1/jobs/${encodeURIComponent(jobId)}/events`);
  let last = 0;
  source.addEventListener("open", () => handlers.onState("live"));
  source.addEventListener("job", (message) => {
    const event = parseEvent((message as MessageEvent<string>).data);
    if (!event || event.sequence <= last) return;
    last = event.sequence;
    if (event.state !== "RUNNING") source.close();
    handlers.onEvent(event);
  });
  source.addEventListener("error", () => {
    if (source.readyState === EventSource.CLOSED) handlers.onLost();
    else handlers.onState("reconnecting");
  });
  return () => source.close();
}
