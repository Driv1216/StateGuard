import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import recorded from "../test/fixtures/exploration.json";
import recordedSources from "../test/fixtures/exploration-sources.json";
import { FakeEventSource } from "../test/fakeEventSource";
import { AppRoutes } from "./AppRoutes";
import { DashboardProvider } from "./state";

const JOB_ID = `sgjob_${"a".repeat(32)}`;
const project = { schema_version: 1, project_id: "sgproj_test", config_schema_version: 2, configured_app_target: "main:app", ai_provider: null, ai_model: null, ai_api_key_env: null, ai_base_url: null, runtime_configured: true, runtime_mode: "static", runtime: { mode: "static", working_directory: null, environment_bindings: [], startup_timeout_seconds: null, request_timeout_seconds: null, shutdown_timeout_seconds: null, target: null, readiness: null, launch_configured: false }, configured_customer_value_symbol_id: null, configured_fulfilment_policy: null, configured_late_authorisation_policy: null, configured_crash_recovery_policy: null, configured_worker_deployment_policy: null, configured_effect_probe_symbol_id: null };
const semantics = { schema_version: 1, source_currentness: "NOT_CHECKED", project_id: "sgproj_test", recorded: false, recorded_at: null, state: null, basis: null, selected_symbol_id: null, semantic_context_fingerprint: null, resolution_fingerprint: null, bundle_completeness: null, provider_id: null, model: null, provider_failure_code: null, provider_failure_status_code: null, presented_symbol_ids: [], candidates: [], human_basis: null, human_acted_at: null };
const listItem = { ...recorded, tried_count: recorded.trials.length, webhook_path: recorded.target.webhook_path };

const json = (value: object, status = 200) => Promise.resolve(new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } }));
const job = (overrides: object = {}) => ({ schema_version: 1, job_id: JOB_ID, request: { kind: "EXPLORE", max_depth: 3, budget_seconds: 180, keep_going: false }, state: "RUNNING", created_at: "2026-12-01T10:00:00Z", finished_at: null, cancel_requested: false, run_id: null, error: null, last_event_sequence: 0, ...overrides });
const event = (sequence: number, overrides: object = {}) => ({ schema_version: 1, job_id: JOB_ID, sequence, at: "2026-12-01T10:00:00Z", state: "RUNNING", progress: null, run_id: null, error: null, ...overrides });
const finishedSequence = (sequence: number, steps: string[], result: string) => event(sequence, { progress: { kind: "SEQUENCE_FINISHED", completed: sequence, total: 12, steps, result, reason: null } });

let runningJobs: object[] = [];
let explorations: object[] = [];
let currentJob: object = job();
let currentProject: object = project;

function setup(path: string) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const target = `${init?.method ?? "GET"} ${String(input)}`;
    switch (target) {
      case "GET /api/v1/project": return json(currentProject);
      case "PUT /api/v1/config/runtime": return json(currentProject);
      case "GET /api/v1/semantics": return json(semantics);
      case "GET /api/v1/runs": return json({ schema_version: 1, runs: [] });
      case "GET /api/v1/jobs": return json({ schema_version: 1, jobs: runningJobs });
      case "POST /api/v1/jobs": return json(job({ request: JSON.parse(String(init?.body)) }), 202);
      case `GET /api/v1/jobs/${JOB_ID}`: return json(currentJob);
      case `POST /api/v1/jobs/${JOB_ID}/cancel`: return json({ ...runningJobs[0], cancel_requested: true }, 202);
      case "GET /api/v1/explorations": return json({ schema_version: 1, runs: explorations });
      case `GET /api/v1/explorations/${recorded.run_id}`: return json(recorded);
      case `GET /api/v1/explorations/${recorded.run_id}/sources`: return json(recordedSources);
      default: throw new Error(`unexpected request: ${target}`);
    }
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<MemoryRouter initialEntries={[path]}><DashboardProvider><AppRoutes /></DashboardProvider></MemoryRouter>);
  return fetchMock;
}

const stream = async () => {
  await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
  return FakeEventSource.instances[0]!;
};

beforeEach(() => {
  runningJobs = [];
  explorations = [];
  currentJob = job();
  currentProject = project;
  FakeEventSource.instances = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  return () => vi.unstubAllGlobals();
});

it("streams an exploration and opens its counterexample when it ends", async () => {
  const user = userEvent.setup();
  setup("/explorer");
  await screen.findByText("No explorations yet");
  await user.click(await screen.findByRole("button", { name: "Explore" }));
  const source = await stream();
  expect(source.url).toBe(`/api/v1/jobs/${JOB_ID}/events`);

  act(() => source.send(finishedSequence(1, ["CAPTURED"], "VERIFIED PASS")));
  act(() => source.send(finishedSequence(2, ["CAPTURED", "CALLBACK"], "VERIFIED FAIL")));
  // A reconnect may repeat an event. It must not be counted twice.
  act(() => source.send(finishedSequence(2, ["CAPTURED", "CALLBACK"], "VERIFIED FAIL")));
  expect(screen.getByText("2 of 12")).toBeInTheDocument();
  expect(document.querySelectorAll(".job-results li")).toHaveLength(2);

  explorations = [listItem];
  act(() => source.send(event(3, { state: "SUCCEEDED", run_id: recorded.run_id })));
  expect(await screen.findByText("Shortest failing sequence")).toBeInTheDocument();
  expect(source.readyState).toBe(FakeEventSource.CLOSED);
  expect(screen.getByRole("button", { name: "Explore" })).toBeEnabled();
});

it("picks up a running job after a page reload and can cancel it", async () => {
  runningJobs = [job({ request: { kind: "VERIFY" } })];
  const user = userEvent.setup();
  const fetchMock = setup("/failure-lab");
  const source = await stream();
  expect(await screen.findByText("Verification running")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Run verification" })).toBeDisabled();

  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(await screen.findByRole("button", { name: "Cancelling…" })).toBeDisabled();
  act(() => source.send(event(1, { state: "CANCELLED" })));
  expect(await screen.findByText("Cancelled.")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(`/api/v1/jobs/${JOB_ID}/cancel`, expect.anything());
});

it("keeps reading available but blocks changes while a job runs", async () => {
  runningJobs = [job()];
  const user = userEvent.setup();
  setup("/graph");
  await stream();
  expect(await screen.findByRole("button", { name: "Load graph" })).toBeEnabled();
  await user.click(screen.getByRole("link", { name: /Project Setup/ }));
  for (const button of screen.getAllByRole("button", { name: /^Save|^Confirm/ })) expect(button).toBeDisabled();
});

it("says when it is reconnecting and asks the server once the browser gives up", async () => {
  runningJobs = [job()];
  setup("/explorer");
  const source = await stream();
  act(() => source.send(finishedSequence(1, ["CAPTURED"], "VERIFIED PASS")));
  act(() => source.fail(FakeEventSource.CONNECTING));
  expect(screen.getByText(/Reconnecting/)).toBeInTheDocument();

  currentJob = job({ state: "INTERRUPTED" });
  act(() => source.fail(FakeEventSource.CLOSED));
  expect(await screen.findByText(/server stopped before this finished/)).toBeInTheDocument();
});

it("keeps every variable and timeout when the runtime settings are saved", async () => {
  currentProject = { ...project, runtime_mode: "managed", runtime: { ...project.runtime, mode: "managed", working_directory: ".", startup_timeout_seconds: 45, request_timeout_seconds: 12, shutdown_timeout_seconds: 7, environment_bindings: [{ child_name: "APP_SECRET", host_name: "TEST_SECRET" }, { child_name: "APP_ORDER", host_name: "TEST_ORDER" }] } };
  const user = userEvent.setup();
  const fetchMock = setup("/setup");
  await screen.findByDisplayValue("APP_ORDER");
  await user.click(screen.getByRole("button", { name: "Save runtime" }));
  const sent = fetchMock.mock.calls.find(([, init]) => init?.method && init.method !== "GET");
  expect(JSON.parse(String(sent?.[1]?.body))).toMatchObject({
    mode: "managed",
    env_from_host: { APP_SECRET: "TEST_SECRET", APP_ORDER: "TEST_ORDER" },
    startup_timeout_seconds: 45,
    request_timeout_seconds: 12,
    shutdown_timeout_seconds: 7,
  });
});
