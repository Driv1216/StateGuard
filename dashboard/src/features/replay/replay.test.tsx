import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type { ExplorationRun, ExplorationSources } from "../../api/contracts";
// A real run against the demo's naive_fix stage, exactly as StateGuard stored it.
import recorded from "../../test/fixtures/exploration.json";
import recordedSources from "../../test/fixtures/exploration-sources.json";
import { Replay } from "./Replay";
import { buildFrames, decisiveFrame, verdictSentence } from "./model";

const run = recorded as unknown as ExplorationRun;
const sources = recordedSources as unknown as ExplorationSources;
const failing = (violation: string) => {
  const found = run.counterexamples.find((item) => item.violation === violation)!;
  return run.trials.find((trial) => trial.ordinal === found.trial_ordinal)!;
};

describe("replay of recorded counterexamples", () => {
  it("opens a duplicate delivery on the surplus return", () => {
    const frames = buildFrames(failing("DUPLICATE_VALUE"));
    const frame = frames[decisiveFrame(frames)];
    expect(frame).toMatchObject({ from: "value", to: "workerA", returned: 2 });
    expect(frames[0]).toMatchObject({ from: "razorpay", to: "workerA" });
    expect(frames.some((item) => item.from === "browser")).toBe(true);
    expect(verdictSentence(failing("DUPLICATE_VALUE"))).toContain("2 times");
  });

  it("shows a lost payment as a killed worker and a redelivery that delivers nothing", () => {
    const frames = buildFrames(failing("LOST_VALUE"));
    expect(frames.find((item) => item.label === "Process killed")).toMatchObject({ from: "workerA", tone: "fault" });
    expect(frames.at(-1)).toMatchObject({ from: "workerB", to: "razorpay", returned: 0 });
    expect(verdictSentence(failing("LOST_VALUE"))).toContain("received nothing");
  });

  it("never claims a verdict for a sequence that was not proven", () => {
    const trial = failing("DUPLICATE_VALUE");
    expect(verdictSentence({ ...trial, state: "UNVERIFIED", outcome: null })).toContain("could not prove");
  });

  it("steps through observations and follows them in the source", async () => {
    const user = userEvent.setup();
    const trial = failing("LOST_VALUE");
    render(<MemoryRouter><Replay trial={trial} excerpts={sources.excerpts} /></MemoryRouter>);
    const rows = within(screen.getAllByRole("list")[0]!).getAllByRole("button");
    expect(rows).toHaveLength(trial.timeline.length);
    expect(rows.at(-1)).toHaveAttribute("aria-current", "step");
    expect(screen.getByRole("button", { name: "Next observation" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /Fulfilment starts/ }));
    expect(screen.getByLabelText(/^Source of app.domain.mint_admission_pass/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Safety Graph" })).toHaveAttribute("href", expect.stringMatching(/^\/graph#/));
    await user.click(screen.getByRole("button", { name: "Next observation" }));
    expect(screen.getByRole("button", { name: /Process killed/ })).toHaveAttribute("aria-current", "step");
  });

  it("does not show source lines once the file has changed", () => {
    const stale = sources.excerpts.map((item) => ({ ...item, lines: null }));
    render(<MemoryRouter><Replay trial={failing("LOST_VALUE")} excerpts={stale} /></MemoryRouter>);
    expect(screen.getByText(/file has changed since the run/)).toBeInTheDocument();
  });

  it("marks a repeated call red only when the failure was proven", () => {
    const failed = failing("DUPLICATE_VALUE");
    const { unmount } = render(<MemoryRouter><Replay trial={failed} excerpts={[]} /></MemoryRouter>);
    expect(screen.getByRole("img", { name: /finished 2 times/ })).toBeInTheDocument();
    expect(document.querySelectorAll(".stub-surplus")).toHaveLength(1);
    unmount();

    render(<MemoryRouter><Replay trial={{ ...failed, state: "PASSED", result: "VERIFIED PASS" }} excerpts={[]} /></MemoryRouter>);
    expect(document.querySelectorAll(".stub-extra")).toHaveLength(1);
    expect(document.querySelectorAll(".stub-surplus")).toHaveLength(0);
  });

  it("calls a payment lost only at the end of the sequence", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Replay trial={failing("LOST_VALUE")} excerpts={[]} /></MemoryRouter>);
    expect(screen.getByText("Nothing")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Previous observation" }));
    expect(screen.getByText("Not yet")).toBeInTheDocument();
  });
});
