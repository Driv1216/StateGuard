import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useReducer,
  useRef,
} from "react";

import { ApiBlockedError, api, errorMessage } from "../api/client";
import { type StreamState, followJob } from "../api/jobStream";
import { RECORDED } from "../api/recorded";
import type {
  ApplicabilityArtifact,
  ExplorationListItem,
  ExplorationRun,
  ExplorationSources,
  FindingComparison,
  FullRun,
  GraphArtifact,
  Job,
  JobEvent,
  JobRequest,
  ProjectAnalysis,
  ProjectSetup,
  RemediationAssistance,
  RunComparison,
  RunListItem,
  RunReport,
  RuntimeCapability,
  RuntimeConfigRequest,
  SemanticOperation,
  SemanticSnapshot,
} from "../api/contracts";

interface DashboardState {
  loading: boolean;
  startupError: string | null;
  actionError: string | null;
  busyAction: string | null;
  verificationPending: boolean;
  announcement: string;
  project: ProjectSetup | null;
  semantics: SemanticSnapshot | null;
  analysis: ProjectAnalysis | null;
  semanticOperation: SemanticOperation | null;
  graph: GraphArtifact | null;
  applicability: ApplicabilityArtifact | null;
  runtime: RuntimeCapability | null;
  runs: RunListItem[];
  selectedRunId: string | null;
  selectedReport: RunReport | null;
  fullRuns: Record<string, FullRun>;
  remediation: Record<string, RemediationAssistance>;
  comparisons: Record<string, FindingComparison>;
  job: Job | null;
  jobEvents: JobEvent[];
  jobStream: StreamState;
  explorations: ExplorationListItem[] | null;
  exploration: ExplorationRun | null;
  explorationSources: ExplorationSources | null;
  runComparison: RunComparison | null;
}

const initialState: DashboardState = {
  loading: true,
  startupError: null,
  actionError: null,
  busyAction: null,
  verificationPending: false,
  announcement: "Loading recorded StateGuard state.",
  project: null,
  semantics: null,
  analysis: null,
  semanticOperation: null,
  graph: null,
  applicability: null,
  runtime: null,
  runs: [],
  selectedRunId: null,
  selectedReport: null,
  fullRuns: {},
  remediation: {},
  comparisons: {},
  job: null,
  jobEvents: [],
  jobStream: "connecting",
  explorations: null,
  exploration: null,
  explorationSources: null,
  runComparison: null,
};

type Action =
  | { type: "startup_ok"; project: ProjectSetup; semantics: SemanticSnapshot; runs: RunListItem[]; report: RunReport | null; job: Job | null }
  | { type: "startup_error"; message: string }
  | { type: "busy"; action: string }
  | { type: "idle"; announcement: string }
  | { type: "error"; message: string }
  | { type: "verification_start" }
  | { type: "verification_finish" }
  | { type: "project"; value: ProjectSetup }
  | { type: "semantics"; value: SemanticSnapshot }
  | { type: "analysis"; value: ProjectAnalysis }
  | { type: "semantic_operation"; value: SemanticOperation }
  | { type: "graph"; value: GraphArtifact }
  | { type: "applicability"; value: ApplicabilityArtifact }
  | { type: "runtime"; value: RuntimeCapability }
  | { type: "runs"; value: RunListItem[] }
  | { type: "report"; value: RunReport }
  | { type: "full_run"; value: FullRun }
  | { type: "remediation"; occurrenceId: string; value: RemediationAssistance }
  | { type: "job"; value: Job }
  | { type: "job_event"; value: JobEvent }
  | { type: "job_stream"; value: StreamState }
  | { type: "explorations"; value: ExplorationListItem[] }
  | { type: "exploration"; run: ExplorationRun; sources: ExplorationSources }
  | { type: "run_comparison"; value: RunComparison | null }
  | { type: "reverification"; occurrenceId: string; run: FullRun; comparison: FindingComparison };

function reducer(state: DashboardState, action: Action): DashboardState {
  switch (action.type) {
    case "startup_ok":
      return {
        ...state,
        loading: false,
        project: action.project,
        semantics: action.semantics,
        runs: action.runs,
        selectedRunId: action.report?.run_id ?? null,
        selectedReport: action.report,
        job: action.job,
        announcement: "Recorded StateGuard state loaded.",
      };
    case "startup_error":
      return { ...state, loading: false, startupError: action.message, announcement: action.message };
    case "busy":
      return { ...state, busyAction: action.action, actionError: null, announcement: `${action.action}.` };
    case "idle":
      return { ...state, busyAction: null, actionError: null, announcement: action.announcement };
    case "error":
      return { ...state, busyAction: null, actionError: action.message, announcement: action.message };
    case "verification_start":
      return {
        ...state,
        verificationPending: true,
        busyAction: "Verification running",
        actionError: null,
        announcement: "Verification running. Server actions are temporarily unavailable.",
      };
    case "verification_finish":
      return { ...state, verificationPending: false, busyAction: null };
    case "project":
      return {
        ...state,
        project: action.value,
        analysis: null,
        semanticOperation: null,
        graph: null,
        applicability: null,
        runtime: null,
      };
    case "semantics":
      return { ...state, semantics: action.value };
    case "analysis":
      return { ...state, analysis: action.value, applicability: action.value.applicability };
    case "semantic_operation":
      return {
        ...state,
        semanticOperation: action.value,
        analysis:
          state.analysis && action.value.artifact.resolution?.selected_symbol_id
            ? {
                ...state.analysis,
                semantics: {
                  ...state.analysis.semantics,
                  state: action.value.artifact.resolution.state,
                  basis: action.value.artifact.resolution.basis,
                  selected_symbol_id: action.value.artifact.resolution.selected_symbol_id,
                  resolution_fingerprint:
                    action.value.artifact.resolution_fingerprint ?? null,
                  matching_artifact_current: true,
                },
              }
            : state.analysis,
      };
    case "graph":
      return { ...state, graph: action.value };
    case "applicability":
      return { ...state, applicability: action.value };
    case "runtime":
      return { ...state, runtime: action.value };
    case "runs":
      return { ...state, runs: action.value };
    case "report":
      return { ...state, selectedRunId: action.value.run_id, selectedReport: action.value, runComparison: null };
    case "full_run":
      return {
        ...state,
        selectedRunId: action.value.run_id,
        selectedReport: action.value,
        runComparison: state.selectedRunId === action.value.run_id ? state.runComparison : null,
        fullRuns: { ...state.fullRuns, [action.value.run_id]: action.value },
      };
    case "remediation":
      return {
        ...state,
        remediation: { ...state.remediation, [action.occurrenceId]: action.value },
      };
    case "job":
      return {
        ...state,
        job: action.value,
        jobEvents: state.job?.job_id === action.value.job_id ? state.jobEvents : [],
        jobStream: state.job?.job_id === action.value.job_id ? state.jobStream : "connecting",
        actionError: null,
        announcement: `${jobTitle(action.value.request)} ${action.value.state.toLowerCase()}.`,
      };
    case "job_event": {
      if (!state.job || state.job.job_id !== action.value.job_id) return state;
      const job = {
        ...state.job,
        state: action.value.state,
        run_id: action.value.run_id,
        error: action.value.error,
        last_event_sequence: action.value.sequence,
      };
      return {
        ...state,
        job,
        jobStream: "live",
        jobEvents: [...state.jobEvents, action.value],
        announcement:
          job.state === "RUNNING"
            ? state.announcement
            : `${jobTitle(job.request)} ${job.state.toLowerCase()}.`,
      };
    }
    case "job_stream":
      return { ...state, jobStream: action.value };
    case "explorations":
      return { ...state, explorations: action.value };
    case "exploration":
      return { ...state, exploration: action.run, explorationSources: action.sources };
    case "run_comparison":
      return { ...state, runComparison: action.value };
    case "reverification":
      return {
        ...state,
        fullRuns: { ...state.fullRuns, [action.run.run_id]: action.run },
        comparisons: { ...state.comparisons, [action.occurrenceId]: action.comparison },
      };
  }
}

export function jobTitle(request: JobRequest) {
  return request.kind === "VERIFY" ? "Verification" : "Exploration";
}

interface DashboardActions {
  analyze(): Promise<void>;
  resolveSemantics(): Promise<void>;
  confirmSemantics(symbolId: string): Promise<void>;
  assessRuntime(): Promise<void>;
  loadGraph(): Promise<void>;
  analyzeApplicability(): Promise<void>;
  selectRun(runId: string): Promise<void>;
  loadFullRun(runId: string): Promise<void>;
  runVerification(): Promise<void>;
  startExploration(options: { max_depth: number; budget_seconds: number; keep_going: boolean }): Promise<void>;
  cancelJob(): Promise<void>;
  loadExplorations(): Promise<void>;
  selectExploration(runId: string): Promise<void>;
  compareRuns(baseRunId: string | null): Promise<void>;
  confirmEffectProbe(symbol: string): Promise<void>;
  requestRemediation(runId: string, occurrenceId: string): Promise<void>;
  reverifyFinding(runId: string, occurrenceId: string): Promise<void>;
  configureAi(body: Parameters<typeof api.configureAi>[0]): Promise<void>;
  configureRuntime(body: RuntimeConfigRequest): Promise<void>;
  confirmPolicy(body: Parameters<typeof api.confirmPolicy>[0]): Promise<void>;
}

const StateContext = createContext<DashboardState | null>(null);
const ActionsContext = createContext<DashboardActions | null>(null);

export function DashboardProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    let current = true;
    void (async () => {
      try {
        const [project, semantics, runList, jobList] = await Promise.all([
          api.project(),
          api.semantics(),
          api.runs(),
          api.jobs(),
        ]);
        // The recorded demo opens every page on the same broken version the explorer shows.
        const broken = RECORDED ? runList.runs.find((run) => run.summary.verified_fail > 0) : undefined;
        const report = broken ? await api.runReport(broken.run_id) : runList.runs.length > 0 ? await api.latestRun() : null;
        if (current) dispatch({ type: "startup_ok", project, semantics, runs: runList.runs, report, job: jobList.jobs.find((item) => item.state === "RUNNING") ?? null });
      } catch (error) {
        if (current) dispatch({ type: "startup_error", message: errorMessage(error) });
      }
    })();
    return () => {
      current = false;
    };
  }, []);

  const ensureAvailable = useCallback(() => {
    if (stateRef.current.verificationPending || stateRef.current.job?.state === "RUNNING") {
      throw new ApiBlockedError();
    }
  }, []);

  const openExploration = useCallback(async (runId: string) => {
    const [run, sources] = await Promise.all([api.exploration(runId), api.explorationSources(runId)]);
    dispatch({ type: "exploration", run, sources });
  }, []);

  const loadJobResult = useCallback(
    async (job: Job) => {
      try {
        if (job.error) {
          dispatch({ type: "error", message: job.error.message });
        } else if (job.request.kind === "VERIFY") {
          if (job.run_id) dispatch({ type: "full_run", value: await api.fullRun(job.run_id) });
          dispatch({ type: "runs", value: (await api.runs()).runs });
        } else {
          if (job.run_id) await openExploration(job.run_id);
          dispatch({ type: "explorations", value: (await api.explorations()).runs });
        }
      } catch (error) {
        dispatch({ type: "error", message: errorMessage(error) });
      }
    },
    [openExploration],
  );

  const runningJobId = state.job?.state === "RUNNING" ? state.job.job_id : null;
  useEffect(() => {
    if (!runningJobId) return;
    let current = true;
    const stop = followJob(runningJobId, {
      onState: (value) => dispatch({ type: "job_stream", value }),
      onEvent: (value) => {
        dispatch({ type: "job_event", value });
        const job = stateRef.current.job;
        if (value.state !== "RUNNING" && job) {
          void loadJobResult({ ...job, state: value.state, run_id: value.run_id, error: value.error });
        }
      },
      onLost: () => {
        void api.job(runningJobId).then(
          (job) => {
            if (!current) return;
            dispatch({ type: "job", value: job });
            if (job.state !== "RUNNING") void loadJobResult(job);
          },
          (error) => current && dispatch({ type: "error", message: errorMessage(error) }),
        );
      },
    });
    return () => {
      current = false;
      stop();
    };
  }, [runningJobId, loadJobResult]);

  const perform = useCallback(
    async <T,>(
      label: string,
      operation: () => Promise<T>,
      apply: (value: T) => void,
      // The server answers reads while a job runs, but refuses anything that writes.
      access: "read" | "write" = "write",
    ) => {
      if (access === "write") ensureAvailable();
      dispatch({ type: "busy", action: label });
      try {
        const value = await operation();
        apply(value);
        dispatch({ type: "idle", announcement: `${label} complete.` });
      } catch (error) {
        dispatch({ type: "error", message: errorMessage(error) });
      }
    },
    [ensureAvailable],
  );

  const actions = useMemo<DashboardActions>(
    () => ({
      analyze: () => perform("Analyzing project", api.analyze, (value) => dispatch({ type: "analysis", value })),
      resolveSemantics: () =>
        perform("Resolving customer value", api.resolveSemantics, (value) =>
          dispatch({ type: "semantic_operation", value }),
        ),
      confirmSemantics: async (symbolId) => {
        await perform(
          "Confirming customer value",
          () => api.confirmSemantics(symbolId),
          (value) => dispatch({ type: "semantic_operation", value }),
        );
        if (!stateRef.current.actionError && !stateRef.current.verificationPending) {
          try {
            dispatch({ type: "semantics", value: await api.semantics() });
          } catch (error) {
            dispatch({ type: "error", message: errorMessage(error) });
          }
        }
      },
      assessRuntime: () =>
        perform("Assessing runtime", api.assessRuntime, (value) => dispatch({ type: "runtime", value })),
      loadGraph: () => perform("Loading Safety Graph", api.graph, (value) => dispatch({ type: "graph", value }), "read"),
      analyzeApplicability: () =>
        perform("Analyzing applicability", api.applicability, (value) =>
          dispatch({ type: "applicability", value }),
        ),
      selectRun: (runId) =>
        perform("Loading run report", () => api.runReport(runId), (value) =>
          dispatch({ type: "report", value }), "read",
        ),
      loadFullRun: async (runId) => {
        if (stateRef.current.fullRuns[runId]) return;
        await perform("Loading full evidence", () => api.fullRun(runId), (value) =>
          dispatch({ type: "full_run", value }), "read",
        );
      },
      runVerification: () =>
        perform("Starting verification", () => api.startJob({ kind: "VERIFY" }), (value) =>
          dispatch({ type: "job", value }),
        ),
      startExploration: (options) =>
        perform("Starting exploration", () => api.startJob({ kind: "EXPLORE", ...options }), (value) =>
          dispatch({ type: "job", value }),
        ),
      cancelJob: async () => {
        const job = stateRef.current.job;
        if (job?.state !== "RUNNING") return;
        await perform("Cancelling", () => api.cancelJob(job.job_id), (value) => {
          // The stream reports the end. Only a job that is still running needs the flag.
          if (stateRef.current.job?.state === "RUNNING") dispatch({ type: "job", value: { ...value, state: "RUNNING" } });
        }, "read");
      },
      loadExplorations: () =>
        perform("Loading explorations", async () => {
          const list = (await api.explorations()).runs;
          // The recorded demo opens on the failure it exists to show.
          const first = (RECORDED && list.find((item) => item.counterexamples.length > 0)) || list[0];
          if (first && !stateRef.current.exploration) await openExploration(first.run_id);
          return list;
        }, (value) => dispatch({ type: "explorations", value }), "read"),
      selectExploration: (runId) =>
        perform("Loading exploration", () => openExploration(runId), () => undefined, "read"),
      compareRuns: async (baseRunId) => {
        const current = stateRef.current.selectedRunId;
        if (!baseRunId || !current) {
          dispatch({ type: "run_comparison", value: null });
          return;
        }
        await perform("Comparing runs", () => api.compareRuns(baseRunId, current), (value) =>
          dispatch({ type: "run_comparison", value }), "read",
        );
      },
      confirmEffectProbe: (symbol) =>
        perform("Confirming effect probe", () => api.confirmEffectProbe(symbol), (value) =>
          dispatch({ type: "project", value }),
        ),
      requestRemediation: (runId, occurrenceId) =>
        perform(
          "Generating grounded assistance",
          () => api.remediationAssistance(runId, occurrenceId),
          (value) => dispatch({ type: "remediation", occurrenceId, value }),
        ),
      reverifyFinding: async (runId, occurrenceId) => {
        ensureAvailable();
        dispatch({ type: "verification_start" });
        try {
          const result = await api.reverifyFinding(runId, occurrenceId);
          dispatch({
            type: "reverification",
            occurrenceId,
            run: result.run,
            comparison: result.comparison,
          });
          dispatch({ type: "runs", value: (await api.runs()).runs });
          dispatch({ type: "verification_finish" });
          dispatch({ type: "idle", announcement: "Canonical re-verification complete." });
        } catch (error) {
          dispatch({ type: "verification_finish" });
          dispatch({ type: "error", message: errorMessage(error) });
        }
      },
      configureAi: (body) =>
        perform("Saving AI configuration", () => api.configureAi(body), (value) =>
          dispatch({ type: "project", value }),
        ),
      configureRuntime: (body) =>
        perform("Saving runtime configuration", () => api.configureRuntime(body), (value) =>
          dispatch({ type: "project", value }),
        ),
      confirmPolicy: (body) =>
        perform("Confirming merchant policy", () => api.confirmPolicy(body), (value) =>
          dispatch({ type: "applicability", value }),
        ),
    }),
    [ensureAvailable, openExploration, perform],
  );

  return (
    <StateContext.Provider value={state}>
      <ActionsContext.Provider value={actions}>{children}</ActionsContext.Provider>
    </StateContext.Provider>
  );
}

export function useDashboardState() {
  const value = useContext(StateContext);
  if (!value) throw new Error("Dashboard state is unavailable");
  return value;
}

export function useDashboardActions() {
  const value = useContext(ActionsContext);
  if (!value) throw new Error("Dashboard actions are unavailable");
  return value;
}

export function useServerActionDisabled() {
  const { loading, busyAction, verificationPending, job } = useDashboardState();
  return RECORDED || loading || busyAction !== null || verificationPending || job?.state === "RUNNING";
}

export function useReadDisabled() {
  const { loading, busyAction } = useDashboardState();
  return loading || busyAction !== null;
}
