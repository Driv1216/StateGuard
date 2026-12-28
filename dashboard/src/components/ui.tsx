import { type ReactNode, useEffect, useRef } from "react";

import type { ApplicabilityState, EvidenceTier, ResultState, RunListItem } from "../api/contracts";

export function PageHeader({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        <div className="page-intro">{children}</div>
      </div>
      {actions ? <div className="page-actions">{actions}</div> : null}
    </header>
  );
}

/** A sheet of content. With an aside, the heading and explanation sit beside the content. */
export function Panel({ title, aside, children, className = "" }: { title?: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  const heading = title ? <h2>{title}</h2> : null;
  return aside !== undefined
    ? <section className={`panel panel-split ${className}`.trim()}><div className="panel-aside">{heading}{aside}</div><div className="panel-body">{children}</div></section>
    : <section className={`panel ${className}`.trim()}>{heading}{children}</section>;
}

export function StateMessage({ kind = "empty", title, children }: { kind?: "loading" | "empty" | "blocked" | "error"; title: string; children: ReactNode }) {
  return (
    <div className={`state-message state-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <strong>{title}</strong>
      <span>{children}</span>
    </div>
  );
}

const KEEP_CASE = /^(SG|AI|HTTP|E[0-4])$/;

/** Turns a contract name such as VERIFIED_FAIL into words, without changing which word it is. */
export function words(value: string): string {
  const text = value.replaceAll("_", " ").split(" ")
    .map((word) => (word === "RAZORPAY" ? "Razorpay" : KEEP_CASE.test(word) ? word : word.toLowerCase()))
    .join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Softens constants inside a backend label. Function names and routes stay exactly as they are. */
export function plainLabel(label: string): string {
  return label.replace(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g, (constant, offset) => (offset === 0 ? words(constant) : words(constant).toLowerCase()));
}

export function StatusBadge({ value }: { value: ResultState | ApplicabilityState | string }) {
  const tone =
    value === "VERIFIED FAIL"
      ? "critical"
      : value === "VERIFIED PASS"
        ? "positive"
        : value === "STATIC WARNING" || value === "UNVERIFIED"
          ? "warning"
          : value === "NEEDS INPUT" || value === "NEEDS_INPUT" || value === "INDETERMINATE"
            ? "attention"
            : "neutral";
  return <span className={`badge badge-${tone}`}>{words(value)}</span>;
}

export function EvidenceBadge({ value }: { value: EvidenceTier | null }) {
  return <span className="evidence">{value ? words(value) : "No evidence tier"}</span>;
}

export function runLabel(run: RunListItem): string {
  const { verified_fail: failed, verified_pass: passed } = run.summary;
  return `${formatDate(run.completed_at)}, ${failed} failed, ${passed} passed`;
}

export function DefinitionList({ items }: { items: Array<[string, ReactNode]> }) {
  return (
    <dl className="definition-list">
      {items.map(([term, value]) => (
        <div key={term}>
          <dt>{term}</dt>
          <dd>{value ?? "Not recorded"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Fingerprint({ value }: { value: string | null | undefined }) {
  return value ? <code className="fingerprint" title={value}>{value.slice(0, 12)}…</code> : <span>Not recorded</span>;
}

export function Dialog({ title, children, onClose }: { title: string; children: ReactNode; onClose(): void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} className="dialog" onCancel={onClose} onClick={(event) => {
      if (event.target === ref.current) onClose();
    }}>
      <div className="dialog-heading">
        <h2>{title}</h2>
        <button className="icon-button" onClick={onClose} aria-label="Close dialog">×</button>
      </div>
      {children}
    </dialog>
  );
}

export function Button({ children, variant = "secondary", ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "quiet" }) {
  return <button className={`button button-${variant}`} {...props}>{children}</button>;
}

export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint ? <small>{hint}</small> : null}
      {error ? <small className="field-error">{error}</small> : null}
    </label>
  );
}

export function formatDate(value: string | null | undefined) {
  if (!value) return "Not recorded";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

export function formatLocation(value: { path: string; line_start: number; column_start: number } | null | undefined) {
  return value ? `${value.path}:${value.line_start}:${value.column_start}` : "No source location";
}
