import { describe, expect, it } from "vitest";
import { canConnect, readGraph, writeGraph } from "./graph-adapter";

function definition() {
  return {
    version: 1, history: [], globals: { locale: "en" }, layout: {
      viewport: { zoom: 0.75 }, nodes: { begin: { x: 1, y: 2, pinned: true } },
    },
    components: {
      begin: { obj: { component_name: "Begin" }, upstream: [], downstream: ["retrieval"] },
      retrieval: { obj: { component_name: "Retrieval", params: { dataset_ids: ["dataset-a"] } }, upstream: ["begin"], downstream: ["message"] },
      message: { obj: { component_name: "Message" }, upstream: ["retrieval"], downstream: [] },
      extra: { obj: { component_name: "LLM" }, upstream: [], downstream: [] },
    },
  };
}

describe("workflow graph adapter", () => {
  it("serializes both edge directions and preserves saved draft fields", () => {
    const original = definition();
    const graph = readGraph(original);
    expect(graph.nodes[0].position).toEqual({ x: 1, y: 2 });
    graph.nodes[0] = { ...graph.nodes[0], position: { x: 20, y: 30 } };
    graph.edges.push({ source: "message", target: "extra" });
    const saved = writeGraph(graph);
    expect(saved.components).toMatchObject({
      message: { upstream: ["retrieval"], downstream: ["extra"] },
      extra: { upstream: ["message"], downstream: [] },
      retrieval: { obj: original.components.retrieval.obj },
    });
    expect(saved.layout).toMatchObject({ viewport: { zoom: 0.75 }, nodes: { begin: { x: 20, y: 30, pinned: true } } });
    expect(saved.globals).toEqual(original.globals);
    expect(original.layout.nodes.begin.x).toBe(1);
  });

  it("refuses cycles, duplicate edges and upstream connections into Begin", () => {
    const graph = readGraph(definition());
    expect(canConnect(graph, "message", "extra")).toBe(true);
    expect(canConnect(graph, "message", "retrieval")).toBe(false);
    expect(canConnect(graph, "retrieval", "retrieval")).toBe(false);
    expect(canConnect(graph, "begin", "retrieval")).toBe(false);
    expect(canConnect(graph, "extra", "begin")).toBe(false);
  });
});
