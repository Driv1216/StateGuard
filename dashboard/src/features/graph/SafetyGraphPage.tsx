import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { Background, Controls, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import { RECORDED } from "../../api/recorded";
import { useDashboardActions, useDashboardState, useReadDisabled } from "../../app/state";
import type { GraphEdgeRecord, GraphNodeRecord } from "../../api/contracts";
import { Button, DefinitionList, Fingerprint, PageHeader, Panel, StateMessage, formatLocation, plainLabel, words } from "../../components/ui";
import { layoutGraph, type GraphEdgeData, type GraphNodeData } from "./layout";

export function SafetyGraphPage() {
  const state = useDashboardState();
  const actions = useDashboardActions();
  const disabled = useReadDisabled();
  const requestedNodeId = useLocation().hash.slice(1);
  const [selection, setSelection] = useState<{ type: "node"; value: GraphNodeRecord } | { type: "edge"; value: GraphEdgeRecord } | null>(null);
  const layout = useMemo(() => (state.graph ? layoutGraph(state.graph) : { nodes: [], edges: [] }), [state.graph]);
  // A replay links here with the node it was showing.
  const { graph, loading } = state;
  useEffect(() => {
    if (loading) return;
    if (!graph) {
      // A live graph is built from the source on request. The recorded one is only a file.
      if (RECORDED || requestedNodeId) void actions.loadGraph();
      return;
    }
    const node = graph.nodes.find((item) => item.node_id === requestedNodeId);
    if (node) setSelection({ type: "node", value: node });
  }, [requestedNodeId, graph, loading, actions]);
  const nodes = useMemo(
    () => layout.nodes.map((node) => ({ ...node, data: { ...node.data, label: <><small>{words(node.data.record.kind)}</small>{plainLabel(node.data.record.label)}</> }, selected: selection?.type === "node" && node.id === selection.value.node_id })),
    [layout.nodes, selection],
  );
  const diagnostics = new Map<string, number>();
  for (const item of graph?.diagnostics ?? []) {
    const text = `${words(item.code)} (${words(item.impact).toLowerCase()})`;
    diagnostics.set(text, (diagnostics.get(text) ?? 0) + 1);
  }
  // Every label at once is unreadable, so a line is named when it or one of its ends is chosen.
  const edges = layout.edges.map((edge) => {
    const chosen = selection?.type === "edge" ? edge.id === selection.value.edge_id
      : selection !== null && (edge.source === selection.value.node_id || edge.target === selection.value.node_id);
    return { ...edge, selected: chosen, label: chosen ? edge.label : undefined };
  });
  const names = new Map(graph?.nodes.map((node) => [node.node_id, plainLabel(node.label)]));
  return (
    <div className="page graph-page">
      <PageHeader title="Payment Safety Graph" actions={RECORDED ? null : <Button variant="primary" disabled={disabled} onClick={() => void actions.loadGraph()}>{state.graph ? "Refresh graph" : "Load graph"}</Button>}>
        How a payment moves through your code, from the webhook or browser to the function that delivers the order. Every box and line links back to a line of source.
      </PageHeader>
      {!state.graph ? <StateMessage title="Graph not loaded">Choose Load graph to read your current code and draw it.</StateMessage> : null}
      {state.graph ? <>
        <div className="graph-meta">
          <span className={`completeness completeness-${state.graph.completeness.toLowerCase()}`}>{words(state.graph.completeness)}</span>
          <span>{state.graph.nodes.length} boxes, {state.graph.edges.length} lines</span>
          <span><Fingerprint value={state.graph.graph_fingerprint} /></span>
        </div>
        {state.graph.diagnostics.length ? <div className="diagnostic-banner"><strong>Parts of the code StateGuard could not follow</strong>{[...diagnostics].map(([text, count]) => <span key={text}>{text}{count > 1 ? `, in ${count} places` : ""}</span>)}</div> : null}
        <div className="graph-layout">
          <div className="graph-canvas" aria-label="Interactive Payment Safety Graph">
            <ReactFlow<Node<GraphNodeData>, Edge<GraphEdgeData>>
              nodes={nodes}
              edges={edges}
              fitView
              fitViewOptions={{ padding: 0.04 }}
              minZoom={0.28}
              maxZoom={1.5}
              nodesConnectable={false}
              elementsSelectable
              onNodeClick={(_, node: Node<GraphNodeData>) => setSelection({ type: "node", value: node.data.record })}
              onEdgeClick={(_, edge: Edge<GraphEdgeData>) => setSelection({ type: "edge", value: edge.data!.record })}
            >
              <Background gap={24} color="var(--rule)" />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
          <Panel title={selection ? (selection.type === "node" ? plainLabel(selection.value.label) : words(selection.value.kind)) : "Nothing selected"} className="graph-detail">
            {!selection ? <p className="muted">Choose a box or a line to see where in the code it comes from and what connects to it.</p> : selection.type === "node" ? <NodeDetail node={selection.value} /> : <EdgeDetail edge={selection.value} />}
          </Panel>
        </div>
        <Panel title="The same graph as a list">
          <div className="text-graph-grid">
            <div><h3>Boxes</h3><ol className="graph-index">{state.graph.nodes.map((node) => <li key={node.node_id}><button onClick={() => setSelection({ type: "node", value: node })}><span>{words(node.kind)}</span><strong>{plainLabel(node.label)}</strong></button></li>)}</ol></div>
            <div><h3>Lines</h3><ol className="graph-index">{state.graph.edges.map((edge) => <li key={edge.edge_id}><button onClick={() => setSelection({ type: "edge", value: edge })}><span>{words(edge.kind)}</span><strong>{names.get(edge.source_node_id) ?? edge.source_node_id} to {names.get(edge.target_node_id) ?? edge.target_node_id}</strong></button></li>)}</ol></div>
          </div>
        </Panel>
      </> : null}
    </div>
  );
}

function Provenance({ records }: { records: GraphNodeRecord["provenance"] }) {
  return <div className="provenance-list">{records.map((record, index) => <div key={`${record.kind}-${record.reference}-${index}`}><strong>{words(record.kind)}</strong><span>{record.reference}</span><code>{formatLocation(record.source_location)}</code></div>)}</div>;
}

function NodeDetail({ node }: { node: GraphNodeRecord }) {
  return <><DefinitionList items={[["Kind", words(node.kind)], ["Node ID", <code>{node.node_id}</code>], ["Backing symbol", <Fingerprint value={node.backing_symbol_id} />]]} /><h3>Where this comes from</h3><Provenance records={node.provenance} />{node.details ? <details><summary>More details</summary><pre>{JSON.stringify(node.details, null, 2)}</pre></details> : null}</>;
}

function EdgeDetail({ edge }: { edge: GraphEdgeRecord }) {
  return <><DefinitionList items={[["Edge ID", <code>{edge.edge_id}</code>], ["Source", <code>{edge.source_node_id}</code>], ["Target", <code>{edge.target_node_id}</code>], ["Kind", words(edge.kind)]]} /><h3>Where this comes from</h3><Provenance records={edge.provenance} />{edge.branch ? <details><summary>Branch evidence</summary><pre>{JSON.stringify(edge.branch, null, 2)}</pre></details> : null}</>;
}
