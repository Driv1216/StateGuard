import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import type { SequenceTrial, SourceExcerpt } from "../../api/contracts";
import { Button, Panel, StatusBadge } from "../../components/ui";
import {
  LANES,
  LANE_LABELS,
  type ReplayFrame,
  buildFrames,
  decisiveFrame,
  formatElapsed,
  stepLabel,
  verdictSentence,
} from "./model";

const PLAY_INTERVAL_MS = 700;

export function Replay({ trial, excerpts }: { trial: SequenceTrial; excerpts: SourceExcerpt[] }) {
  const frames = useMemo(() => buildFrames(trial), [trial]);
  const [index, setIndex] = useState(() => decisiveFrame(frames));
  const [playing, setPlaying] = useState(false);
  const last = frames.length - 1;

  useEffect(() => {
    if (!playing) return;
    if (index >= last) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => setIndex(index + 1), PLAY_INTERVAL_MS);
    return () => window.clearTimeout(timer);
  }, [playing, index, last]);

  const frame = frames[index];
  if (!frame) return <p className="muted">This sequence recorded no observations to replay.</p>;
  const move = (next: number) => {
    setPlaying(false);
    setIndex(Math.min(Math.max(next, 0), last));
  };
  const toggle = () => {
    if (!playing && index >= last) setIndex(0);
    setPlaying(!playing);
  };

  return <div className="replay">
    <div className="replay-controls">
      <Button onClick={toggle}>{playing ? "Pause" : "Play"}</Button>
      <Button aria-label="Previous observation" disabled={index === 0} onClick={() => move(index - 1)}>←</Button>
      <Button aria-label="Next observation" disabled={index === last} onClick={() => move(index + 1)}>→</Button>
      <input
        type="range"
        min={0}
        max={last}
        value={index}
        aria-label="Recorded observation"
        aria-valuetext={`${index + 1} of ${frames.length}: ${frame.label}`}
        onChange={(event) => move(Number(event.target.value))}
      />
      <span className="replay-position">{index + 1} / {frames.length} · {formatElapsed(frame.event.at_us)}</span>
    </div>
    <div className="replay-layout">
      <Timeline frames={frames} index={index} onSelect={move} />
      <div className="replay-side">
        <div className={`replay-verdict verdict-${trial.state.toLowerCase()}`}>
          <StatusBadge value={trial.result} />
          <p>{verdictSentence(trial)}</p>
          <small>
            Fulfilment has returned {frame.returned} {frame.returned === 1 ? "time" : "times"} at this point.
            {trial.outcome?.measure === "EFFECT_PROBE" ? " The verdict uses the merchant's own effect count." : ""}
          </small>
        </div>
        <SourcePanel frame={frame} frames={frames} excerpts={excerpts} />
      </div>
    </div>
  </div>;
}

function Timeline({ frames, index, onSelect }: { frames: ReplayFrame[]; index: number; onSelect(index: number): void }) {
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    // Scroll only the list. scrollIntoView would also move the page.
    const box = list.current;
    const row = box?.querySelector<HTMLElement>("[aria-current]")?.parentElement;
    if (!box || !row) return;
    const top = row.offsetTop;
    if (top < box.scrollTop) box.scrollTop = top;
    else if (top + row.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTop = top + row.offsetHeight - box.clientHeight;
  }, [index]);
  return <div className="replay-timeline">
    <div className="replay-lanes replay-lane-heads" aria-hidden="true">
      <span />{LANES.map((lane) => <strong key={lane}>{LANE_LABELS[lane]}</strong>)}
    </div>
    <ol ref={list} className="replay-rows">
      {frames.map((frame, position) => {
        const from = LANES.indexOf(frame.from);
        const to = LANES.indexOf(frame.to);
        const route = from === to ? LANE_LABELS[frame.from] : `${LANE_LABELS[frame.from]} to ${LANE_LABELS[frame.to]}`;
        const direction = from === to ? "point" : from < to ? "right" : "left";
        return <li key={position}>
          <button
            className={`replay-lanes replay-row${position > index ? " replay-future" : ""}`}
            aria-current={position === index ? "step" : undefined}
            aria-label={`${formatElapsed(frame.event.at_us)}, ${route}: ${frame.label}`}
            onClick={() => onSelect(position)}
          >
            <time>{formatElapsed(frame.event.at_us)}</time>
            <span
              className={`replay-mark mark-${direction} mark-${frame.tone}`}
              style={{ gridColumn: `${Math.min(from, to) + 2} / ${Math.max(from, to) + 3}` }}
            ><span>{frame.label}</span></span>
          </button>
        </li>;
      })}
    </ol>
  </div>;
}

function SourcePanel({ frame, frames, excerpts }: { frame: ReplayFrame; frames: ReplayFrame[]; excerpts: SourceExcerpt[] }) {
  const nodeId = frame.event.graph_node_id;
  const visited = [...new Set(frames.map((item) => item.event.graph_node_id))];
  const byNode = new Map(excerpts.map((item) => [item.graph_node_id, item]));
  const excerpt = byNode.get(nodeId);
  return <Panel eyebrow="Safety Graph and source" className="replay-source">
    <ul className="replay-nodes" aria-label="Safety Graph nodes in this sequence">
      {visited.map((id) => <li key={id} aria-current={id === nodeId ? "true" : undefined}>{byNode.get(id)?.label ?? id}</li>)}
    </ul>
    {excerpt ? <>
      <p className="replay-location"><code>{excerpt.path}:{excerpt.line_start}</code><Link to={`/graph#${nodeId}`}>Open in Safety Graph</Link></p>
      {excerpt.lines
        ? <pre className="replay-code" tabIndex={0} aria-label={`Source of ${excerpt.label}`}>{excerpt.lines.map((line, offset) => {
            const number = excerpt.first_line + offset;
            const inside = number >= excerpt.line_start && number <= excerpt.line_end;
            return <span key={number} className={inside ? "line-active" : undefined}><i>{number}</i>{line || " "}{"\n"}</span>;
          })}</pre>
        : <p className="muted">This file has changed since the run, so its old lines are not shown.</p>}
    </> : <p className="muted">No source location was recorded for this observation.</p>}
  </Panel>;
}

export function StepChain({ steps }: { steps: SequenceTrial["steps"] }) {
  return <ol className="step-chain">{steps.map((step, position) => <li key={position}>{stepLabel(step)}</li>)}</ol>;
}
