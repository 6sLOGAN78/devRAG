import type { WorkflowDefinition } from "@/services/agent-service";
import { asRecord } from "@/services/mapping";

export type Position = { x: number; y: number };
export type CanvasNode = {
  id: string;
  kind: string;
  position: Position;
  spec: Record<string, unknown>;
};
export type CanvasEdge = { source: string; target: string };
export type CanvasGraph = {
  base: WorkflowDefinition;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
};

export function readGraph(base: WorkflowDefinition): CanvasGraph {
  const savedPositions = asRecord(asRecord(base.layout).nodes);
  const entries = Object.entries(asRecord(base.components));
  const nodes = entries.map(([id, component], index) => {
    const spec = asRecord(component);
    const persisted = asRecord(savedPositions[id]);
    const { x, y } = persisted;
    const position = typeof x === "number" && Number.isFinite(x) && typeof y === "number" && Number.isFinite(y)
      ? { x, y }
      : { x: 48 + (index % 4) * 240, y: 80 + Math.floor(index / 4) * 160 };
    const name = asRecord(spec.obj).component_name;
    return { id, position, spec, kind: typeof name === "string" ? name : "" };
  });
  const ids = new Set(nodes.map((node) => node.id));
  const edges = nodes.flatMap(({ id, spec }) => Array.isArray(spec.downstream)
    ? spec.downstream.filter((target): target is string => typeof target === "string" && ids.has(target)).map((target) => ({ source: id, target }))
    : []);
  return { base, nodes, edges };
}

export function writeGraph({ base, nodes, edges }: CanvasGraph): WorkflowDefinition {
  const specs = new Map(nodes.map(({ id, spec }) => [id, { ...spec, upstream: [] as string[], downstream: [] as string[] }]));
  for (const { source, target } of edges) {
    const from = specs.get(source), to = specs.get(target);
    if (!from || !to) continue;
    from.downstream.push(target);
    to.upstream.push(source);
  }
  const layout = asRecord(base.layout);
  const previousPositions = asRecord(layout.nodes);
  return {
    ...base, components: Object.fromEntries(specs),
    layout: {
      ...layout, nodes: Object.fromEntries(nodes.map(({ id, position }) => [id, { ...asRecord(previousPositions[id]), ...position }])),
    },
  };
}

export function canConnect(graph: CanvasGraph, source: string, target: string): boolean {
  const destination = graph.nodes.find((node) => node.id === target);
  if (!destination || destination.kind === "Begin" || source === target || !graph.nodes.some((node) => node.id === source)) return false;
  const downstream = new Map<string, string[]>();
  for (const edge of graph.edges) {
    if (edge.source === source && edge.target === target) return false;
    const next = downstream.get(edge.source) ?? [];
    next.push(edge.target);
    downstream.set(edge.source, next);
  }
  const checked = new Set<string>();
  const pending = [target];
  while (pending.length) {
    const node = pending.pop()!;
    if (node === source) return false;
    if (!checked.has(node)) {
      checked.add(node);
      pending.push(...(downstream.get(node) ?? []));
    }
  }
  return true;
}
