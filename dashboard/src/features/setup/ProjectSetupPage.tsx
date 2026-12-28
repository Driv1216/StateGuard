import { type FormEvent, useEffect, useState } from "react";

import { useDashboardActions, useDashboardState, useServerActionDisabled } from "../../app/state";
import type { CrashRecoveryPolicy, RuntimeConfigRequest, SemanticOperation, SemanticSelectionOption, WorkerDeploymentPolicy } from "../../api/contracts";
import { Button, DefinitionList, Field, Fingerprint, PageHeader, Panel, StateMessage, StatusBadge, formatDate, formatLocation, words } from "../../components/ui";

export function ProjectSetupPage() {
  const state = useDashboardState();
  return (
    <div className="page">
      <PageHeader title="Project Setup">
        Tell StateGuard what it must not guess. This page only handles the names of environment variables, never the secrets in them.
      </PageHeader>
      <SemanticSetup />
      <PolicySetup key={state.project ? "loaded" : "loading"} />
      <RuntimeForm />
      <EffectProbeSetup />
      <AiForm />
      <Panel title="Project" aside={<p>Set in <code>stateguard.yaml</code>. It cannot be changed here.</p>}>
        {state.project ? <DefinitionList items={[["Project ID", <code>{state.project.project_id}</code>], ["App", <code>{state.project.configured_app_target}</code>], ["Config version", `v${state.project.config_schema_version}`]]} /> : <StateMessage kind="loading" title="Loading setup">Reading the project setup.</StateMessage>}
      </Panel>
    </div>
  );
}

function AiForm() {
  const { project } = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const [provider, setProvider] = useState<"gemini" | "openai-compatible">("gemini");
  const [model, setModel] = useState("");
  const [apiKeyEnv, setApiKeyEnv] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  useEffect(() => {
    if (!project) return;
    setProvider(project.ai_provider ?? "gemini");
    setModel(project.ai_model ?? "");
    setApiKeyEnv(project.ai_api_key_env ?? "");
    setBaseUrl(project.ai_base_url ?? "");
  }, [project]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const next: string[] = [];
    if (!model.trim()) next.push("Model is required.");
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(apiKeyEnv)) next.push("API key environment variable must be a portable name.");
    if (provider === "openai-compatible" && !/^https?:\/\//.test(baseUrl)) next.push("OpenAI-compatible providers require an absolute HTTP(S) base URL.");
    setErrors(next);
    if (next.length) return;
    void actions.configureAi({ provider, model: model.trim(), api_key_env: apiKeyEnv, ...(provider === "openai-compatible" ? { base_url: baseUrl.trim() } : {}) });
  };
  return <Panel title="AI model" aside={<p>Optional. A model can suggest the delivery function, explain a failure and draft a patch. It never decides a result.</p>}>
    <form onSubmit={submit} noValidate>
      {errors.length ? <div className="form-summary" role="alert"><strong>Check this form</strong><ul>{errors.map((error) => <li key={error}>{error}</li>)}</ul></div> : null}
      <Field label="Provider"><select value={provider} onChange={(event) => setProvider(event.target.value as typeof provider)}><option value="gemini">Gemini</option><option value="openai-compatible">OpenAI-compatible</option></select></Field>
      <Field label="Model"><input value={model} onChange={(event) => setModel(event.target.value)} autoComplete="off" /></Field>
      <Field label="API key environment variable" hint="Only the name is stored. This page never reads the key."><input value={apiKeyEnv} onChange={(event) => setApiKeyEnv(event.target.value)} autoComplete="off" spellCheck={false} /></Field>
      {provider === "openai-compatible" ? <Field label="Base URL" hint="A full http or https address, without a username, query or fragment."><input type="url" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} autoComplete="off" /></Field> : null}
      <Button variant="primary" disabled={disabled} type="submit">Save AI model</Button>
    </form>
  </Panel>;
}

const ENV_NAME = "[A-Za-z_][A-Za-z0-9_]*";

function RuntimeForm() {
  const { project } = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const [mode, setMode] = useState<"static" | "managed" | "byo">("static");
  const [workingDirectory, setWorkingDirectory] = useState(".");
  const [variables, setVariables] = useState<Array<{ child: string; host: string }>>([]);
  const [targetKind, setTargetKind] = useState<"local" | "declared_test">("local");
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:8000");
  const [readinessPath, setReadinessPath] = useState("/");
  const hiddenLaunch = project?.runtime_mode === "byo" && project.runtime?.launch_configured;
  useEffect(() => {
    if (!project) return;
    setMode(project.runtime_mode);
    setWorkingDirectory(project.runtime?.working_directory ?? ".");
    setVariables((project.runtime?.environment_bindings ?? []).map((item) => ({ child: item.child_name, host: item.host_name })));
    setTargetKind(project.runtime?.target?.kind ?? "local");
    setBaseUrl(project.runtime?.target?.base_url ?? "http://127.0.0.1:8000");
    setReadinessPath(project.runtime?.readiness?.path ?? "/");
  }, [project]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (hiddenLaunch) return;
    let body: RuntimeConfigRequest = { mode: "static" };
    if (mode !== "static") {
      const common = {
        working_directory: workingDirectory || ".",
        // Saving replaces the whole runtime section, so carry over everything this form does not show.
        env_from_host: Object.fromEntries(variables.map((item) => [item.child.trim(), item.host.trim()])),
        startup_timeout_seconds: project?.runtime?.startup_timeout_seconds ?? 20,
        request_timeout_seconds: project?.runtime?.request_timeout_seconds ?? 10,
        shutdown_timeout_seconds: project?.runtime?.shutdown_timeout_seconds ?? 5,
      };
      body = mode === "managed" ? { mode, ...common } : { mode, ...common, target: targetKind === "local" ? { kind: "local", base_url: baseUrl } : { kind: "declared_test", base_url: baseUrl, declaration: "NON_PRODUCTION_TEST_ENVIRONMENT" }, readiness: { path: readinessPath, accepted_statuses: project?.runtime?.readiness?.accepted_statuses ?? [200] } };
    }
    void actions.configureRuntime(body);
  };
  return <Panel title="Running your app" aside={<p>How StateGuard starts your app to test it. Use a test database and test secrets, never production.</p>}>
    {hiddenLaunch ? <StateMessage kind="blocked" title="Edit this in stateguard.yaml">It contains launch arguments this page does not show, and saving here could erase them.</StateMessage> : null}
    <form onSubmit={submit}>
      <Field label="Runtime mode"><select disabled={hiddenLaunch} value={mode} onChange={(event) => setMode(event.target.value as typeof mode)}><option value="managed">StateGuard starts the app</option><option value="byo">I start the app myself</option><option value="static">Read the code only</option></select></Field>
      {mode !== "static" ? <>
        <Field label="Working directory" hint="Relative to the project folder."><input disabled={hiddenLaunch} value={workingDirectory} onChange={(event) => setWorkingDirectory(event.target.value)} /></Field>
<fieldset className="variables" disabled={hiddenLaunch}>
          <legend>Environment variables</legend>
          {variables.map((item, index) => <div className="variable-row" key={index}>
            <Field label="Name inside your app"><input required pattern={ENV_NAME} title="Letters, digits and underscores" value={item.child} onChange={(event) => setVariables(variables.map((other, position) => position === index ? { ...other, child: event.target.value } : other))} autoComplete="off" spellCheck={false} /></Field>
            <Field label="Name in your shell"><input required pattern={ENV_NAME} title="Letters, digits and underscores" value={item.host} onChange={(event) => setVariables(variables.map((other, position) => position === index ? { ...other, host: event.target.value } : other))} autoComplete="off" spellCheck={false} /></Field>
            <Button type="button" variant="quiet" aria-label={`Remove ${item.child || "this variable"}`} onClick={() => setVariables(variables.filter((_, position) => position !== index))}>Remove</Button>
          </div>)}
          <Button type="button" onClick={() => setVariables([...variables, { child: "", host: "" }])}>Add a variable</Button>
        </fieldset>
      </> : null}
      {mode === "byo" ? <>
        <Field label="Where it runs"><select disabled={hiddenLaunch} value={targetKind} onChange={(event) => setTargetKind(event.target.value as typeof targetKind)}><option value="local">This machine</option><option value="declared_test">A test environment, not production</option></select></Field>
        <Field label="Base URL"><input disabled={hiddenLaunch} type="url" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} /></Field>
        <Field label="Readiness path"><input disabled={hiddenLaunch} value={readinessPath} onChange={(event) => setReadinessPath(event.target.value)} /></Field>
      </> : null}
      <Button variant="primary" disabled={disabled || hiddenLaunch} type="submit">Save runtime</Button>
    </form>
  </Panel>;
}

export function getSemanticWorkflowMessage(operation: SemanticOperation): string {
  const artifact = operation.artifact;
  if (artifact.provider_failure) {
    return "Provider resolution failed safely. Current bounded manual options remain available.";
  }
  const isPartialBundle =
    artifact.context?.bundle_completeness === "BUNDLE_PARTIAL" ||
    (Array.isArray(artifact.partial_bundle_suggestions) && artifact.partial_bundle_suggestions.length > 0) ||
    operation.selection_options.some((opt) => opt.kind === "PARTIAL_SUGGESTION");
  if (isPartialBundle) {
    return "AI resolution completed, but source coverage is partial. Provider suggestions require human confirmation.";
  }
  return "Provider-backed candidates are suggestions, not verification authority.";
}

function SemanticSetup() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const [selected, setSelected] = useState("");
  const options = state.semanticOperation?.selection_options ?? [];
  return <Panel title="Delivery function" aside={<p>The function that gives customers what they paid for, such as issuing a ticket. Every result depends on it, so you confirm it yourself.</p>}>
    <div className="semantic-columns">
      <section><h3>Confirmed now</h3>{state.semantics?.recorded ? <><DefinitionList items={[["Status", <StatusBadge value={state.semantics.state ?? "UNMAPPED"} />], ["Recorded", formatDate(state.semantics.recorded_at)], ["Chosen by", state.semantics.basis ? words(state.semantics.basis) : null], ["Function ID", <Fingerprint value={state.semantics.selected_symbol_id} />], ["Code fingerprint", <Fingerprint value={state.semantics.semantic_context_fingerprint} />], ["AI error", state.semantics.provider_failure_code ? words(state.semantics.provider_failure_code) : "None recorded"]]} /><p className="muted">Recorded earlier and not compared with the current code here.</p>{state.semantics.candidates.length ? <ul className="candidate-list recorded">{state.semantics.candidates.map((candidate) => <li key={`${candidate.kind}-${candidate.symbol_id}`}><strong>{words(candidate.kind)}</strong><code>{candidate.symbol_id}</code><p>{candidate.rationale}</p>{candidate.provider_confidence !== null ? <small>The model was {Math.round(candidate.provider_confidence * 100)}% confident. That does not count as proof.</small> : null}</li>)}</ul> : null}</> : <StateMessage title="Not chosen yet">Analyze the project first, then choose a function here.</StateMessage>}</section>
      <section><h3>Choose or change it</h3>{!state.analysis ? <StateMessage title="Analyze first">Go to Overview and choose Analyze so StateGuard can list the functions in your current code.</StateMessage> : <><p className="muted">Using the code as analyzed: <Fingerprint value={state.analysis.source_index_fingerprint} /></p><Button disabled={disabled} onClick={() => void actions.resolveSemantics()}>Resolve customer value</Button></>}
        {state.semanticOperation ? <div className="candidate-workflow"><p>{getSemanticWorkflowMessage(state.semanticOperation)}</p>{options.length ? <><div className="candidate-list">{options.map((option) => <label key={option.symbol_id} className={selected === option.symbol_id ? "selected" : ""}><input type="radio" name="semantic-symbol" value={option.symbol_id} checked={selected === option.symbol_id} onChange={() => setSelected(option.symbol_id)} /><span><strong>{option.qualified_name}</strong><small>{words(option.symbol_kind)} at {formatLocation(option.source_location)}</small>{option.rationale ? <p>{option.rationale}</p> : null}{option.provider_confidence !== null ? <em>The model is {Math.round(option.provider_confidence * 100)}% confident. That does not count as proof.</em> : null}</span></label>)}</div><Button variant="primary" disabled={disabled || !selected} onClick={() => void actions.confirmSemantics(selected)}>Confirm this function</Button></> : <StateMessage title="No functions to choose from">StateGuard found no function on a payment path in the current code.</StateMessage>}</div> : null}
      </section>
    </div>
  </Panel>;
}

function PolicySetup() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const [fulfilment, setFulfilment] = useState<"CAPTURE_REQUIRED" | "AUTHORIZED_ALLOWED">(state.project?.configured_fulfilment_policy ?? "CAPTURE_REQUIRED");
  const [late, setLate] = useState<"FULFIL_LATER" | "DO_NOT_FULFIL">(state.project?.configured_late_authorisation_policy ?? "DO_NOT_FULFIL");
  const [recovery, setRecovery] = useState<CrashRecoveryPolicy | "">(state.project?.configured_crash_recovery_policy ?? "");
  const [workers, setWorkers] = useState<WorkerDeploymentPolicy | "">(state.project?.configured_worker_deployment_policy ?? "");
  return <Panel title="Payment policy" aside={<p>Businesses differ on when to deliver and how they recover from a crash. StateGuard asks, because the right answer changes what counts as a bug.</p>}>
    {!state.analysis ? <StateMessage title="Analyze first">Your policy is confirmed against the current code. Go to Overview and choose Analyze.</StateMessage> : <form className="policy-form" onSubmit={(event) => { event.preventDefault(); void actions.confirmPolicy({ fulfilment, late_authorisation: late, ...(recovery ? { crash_recovery: recovery } : {}), ...(workers ? { worker_deployment: workers } : {}) }); }}>
      <Field label="Deliver when a payment is"><select value={fulfilment} onChange={(event) => setFulfilment(event.target.value as typeof fulfilment)}><option value="CAPTURE_REQUIRED">Captured</option><option value="AUTHORIZED_ALLOWED">Authorized or captured</option></select></Field>
      <Field label="If authorization arrives late"><select value={late} onChange={(event) => setLate(event.target.value as typeof late)}><option value="DO_NOT_FULFIL">Do not deliver</option><option value="FULFIL_LATER">Deliver later</option></select></Field>
      <Field label="After a crash during delivery" hint="Needed to test crashes (SG-10)."><select value={recovery} onChange={(event) => setRecovery(event.target.value as typeof recovery)}><option value="">Not answered</option><option value="WEBHOOK_REDELIVERY">The next webhook recovers it</option><option value="SEPARATE_PROCESS">Something else recovers it</option></select></Field>
      <Field label="Workers in production" hint="Needed to test overlaps (SG-11)."><select value={workers} onChange={(event) => setWorkers(event.target.value as typeof workers)}><option value="">Not answered</option><option value="MULTIPLE_WORKERS">More than one</option><option value="SINGLE_WORKER">Exactly one</option></select></Field>
      <Button variant="primary" disabled={disabled} type="submit">Confirm policy</Button>
    </form>}
  </Panel>;
}

function EffectProbeSetup() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useServerActionDisabled();
  const [symbol, setSymbol] = useState("");
  return <Panel title="Delivery counter" aside={<p>Optional. If your delivery function safely ignores repeats, name a function that takes a payment ID and returns how many times it was really delivered. StateGuard then uses that count.</p>}>
    <DefinitionList items={[["Confirmed counter", state.project?.configured_effect_probe_symbol_id ? <Fingerprint value={state.project.configured_effect_probe_symbol_id} /> : "None"]]} />
    <form className="probe-form" onSubmit={(event) => { event.preventDefault(); void actions.confirmEffectProbe(symbol.trim()); }}>
      <Field label="Function"><input required maxLength={512} placeholder="app.domain.passes_for_payment" value={symbol} onChange={(event) => setSymbol(event.target.value)} /></Field>
      <Button variant="primary" disabled={disabled || !symbol.trim()} type="submit">Confirm counter</Button>
    </form>
  </Panel>;
}
