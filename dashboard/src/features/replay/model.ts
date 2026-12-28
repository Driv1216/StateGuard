import type { ReplayEvent, SequenceStep, SequenceTrial } from "../../api/contracts";

export const LANES = ["browser", "razorpay", "workerA", "workerB", "value"] as const;
export type Lane = (typeof LANES)[number];

export const LANE_LABELS: Record<Lane, string> = {
  browser: "Browser",
  razorpay: "Razorpay",
  workerA: "Worker A",
  workerB: "Worker B",
  value: "Fulfilment",
};

const STEP_LABELS: Record<SequenceStep, string> = {
  CAPTURED: "Captured webhook",
  DUPLICATE: "Duplicate webhook",
  AUTHORIZED: "Authorized webhook",
  CALLBACK: "Browser callback",
  CRASH_AT_VALUE: "Crash during fulfilment",
  REDELIVER: "Webhook redelivered",
  INFLIGHT_DUPLICATE: "Duplicate during fulfilment",
};

const ROLE_LABELS: Record<string, string> = {
  CAPTURED_DELIVERY: "Captured webhook",
  DUPLICATE_DELIVERY: "Duplicate webhook",
  AUTHORIZED_DELIVERY: "Authorized webhook",
  BROWSER_CALLBACK: "Browser callback",
  CRASHED_DELIVERY: "Captured webhook",
  REDELIVERY: "Redelivered webhook",
  HELD_DELIVERY: "Captured webhook",
  INFLIGHT_DELIVERY: "Duplicate webhook",
};

export type Tone = "neutral" | "value" | "fault";

/** One recorded observation, placed on the lanes it touches. */
export interface ReplayFrame {
  event: ReplayEvent;
  from: Lane;
  to: Lane;
  label: string;
  tone: Tone;
  /** How many times the fulfilment function had returned by this moment. */
  returned: number;
}

export function stepLabel(step: SequenceStep): string {
  return STEP_LABELS[step] ?? step.replaceAll("_", " ").toLowerCase();
}

/** Reads a sequence as one phrase: "Captured webhook, then browser callback". */
export function sequenceLabel(steps: SequenceStep[]): string {
  return steps.map((step, position) => (position === 0 ? stepLabel(step) : stepLabel(step).toLowerCase())).join(", then ");
}

export function formatElapsed(microseconds: number): string {
  return microseconds >= 1_000_000
    ? `${(microseconds / 1_000_000).toFixed(2)} s`
    : `${(microseconds / 1000).toFixed(1)} ms`;
}

function place(event: ReplayEvent, sender: Lane, role: string): Omit<ReplayFrame, "event" | "returned"> {
  const worker: Lane = event.worker === "A" ? "workerA" : "workerB";
  switch (event.kind) {
    case "REQUEST_RECEIVED":
      return { from: sender, to: worker, label: role, tone: "neutral" };
    case "CUSTOMER_VALUE_ENTERED":
      return { from: worker, to: "value", label: "Fulfilment starts", tone: "value" };
    case "CUSTOMER_VALUE_RETURNED_NORMALLY":
      return { from: "value", to: worker, label: "Fulfilment returns", tone: "value" };
    case "CUSTOMER_VALUE_EXCEPTION_ESCAPED":
      return { from: "value", to: worker, label: "Fulfilment raises", tone: "fault" };
    case "CUSTOMER_VALUE_HOLD_STARTED":
      return { from: worker, to: worker, label: "Held inside fulfilment", tone: "fault" };
    case "CUSTOMER_VALUE_HOLD_RELEASED":
      return { from: worker, to: worker, label: "Hold released", tone: "fault" };
    case "CUSTOMER_VALUE_PROCESS_TERMINATED":
      return { from: worker, to: worker, label: "Process killed", tone: "fault" };
    case "MERCHANT_ASSIGNMENT_INSTRUCTION_REACHED":
      return { from: worker, to: worker, label: "State write reached", tone: "neutral" };
    case "MERCHANT_ASSIGNMENT_INSTRUCTION_COMPLETED_NORMALLY":
      return { from: worker, to: worker, label: "State write done", tone: "neutral" };
    case "MERCHANT_ASSIGNMENT_INSTRUCTION_RAISED":
      return { from: worker, to: worker, label: "State write raised", tone: "fault" };
    case "RESPONSE_STARTED":
      return { from: worker, to: worker, label: `Responds ${event.status_code ?? ""}`.trim(), tone: "neutral" };
    case "RESPONSE_COMPLETED":
      return { from: worker, to: sender, label: `${event.status_code ?? "Response"} sent`, tone: "neutral" };
    default:
      return {
        from: worker,
        to: worker,
        label: event.kind.replaceAll("_", " ").toLowerCase(),
        tone: "neutral",
      };
  }
}

export function buildFrames(trial: SequenceTrial): ReplayFrame[] {
  let returned = 0;
  return trial.timeline.map((event) => {
    const role = trial.requests[event.request_ordinal]?.role ?? "";
    const sender: Lane = role === "BROWSER_CALLBACK" ? "browser" : "razorpay";
    if (event.kind === "CUSTOMER_VALUE_RETURNED_NORMALLY") returned += 1;
    return { event, ...place(event, sender, ROLE_LABELS[role] ?? "Request"), returned };
  });
}

/** Put the user on the moment that matters: the surplus return, the crash or the end. */
export function decisiveFrame(frames: ReplayFrame[]): number {
  const surplus = frames.findIndex((frame) => frame.returned > 1);
  if (surplus >= 0) return surplus;
  return Math.max(frames.length - 1, 0);
}

export function verdictSentence(trial: SequenceTrial): string {
  const delivered = trial.outcome?.delivered_count;
  if (trial.state === "NOT_REALIZED") {
    return "The app never started the delivery, so there was nothing to interrupt.";
  }
  if (delivered === null || delivered === undefined || trial.state === "UNVERIFIED") {
    return "StateGuard could not prove what this sequence delivered.";
  }
  if (delivered === 0) return "The payment was captured, but the customer received nothing.";
  if (delivered === 1) return "One payment, delivered once.";
  return `One payment, delivered ${delivered} times.`;
}
