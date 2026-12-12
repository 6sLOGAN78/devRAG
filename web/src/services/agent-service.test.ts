import { describe, expect, it, vi } from "vitest";
import { decodeAgentEvent, runAgent } from "./agent-service";
import { postEventStream } from "./sse";

vi.mock("./sse", () => ({ postEventStream: vi.fn() }));

const agentId = "a".repeat(32);
const sessionId = "b".repeat(32);
const messageId = "c".repeat(32);

function frame(type: string, sequence: number, id = messageId) {
  return { code: 0, message: "", data: {
    type, created_at: 1, session_id: sessionId, message_id: id, data: { sequence },
  } };
}

describe("workflow event stream", () => {
  it("rejects malformed envelopes and unexpected event types", () => {
    expect(decodeAgentEvent(frame("node_started", 2))?.data.sequence).toBe(2);
    expect(decodeAgentEvent(frame("unknown", 2))).toBeUndefined();
    expect(decodeAgentEvent(frame("node_started", 0))).toBeUndefined();
    expect(decodeAgentEvent(frame("node_started", 2, "wrong"))).toBeUndefined();
  });

  it("ignores foreign runs, repeated sequence numbers and frames after completion", async () => {
    vi.mocked(postEventStream).mockImplementationOnce(async ({ onFrame }) => {
      onFrame(frame("workflow_started", 1));
      onFrame(frame("message", 2, "d".repeat(32)));
      onFrame(frame("node_started", 2));
      onFrame(frame("message", 2));
      onFrame(frame("workflow_finished", 3));
      onFrame(frame("message", 4));
      return "done";
    });
    const onEvent = vi.fn();
    await expect(runAgent(agentId, "question", new AbortController().signal, onEvent)).resolves.toBe("done");
    expect(onEvent.mock.calls.map(([event]) => event.type)).toEqual(["workflow_started", "node_started", "workflow_finished"]);
  });

  it("treats a missing terminal event as interrupted and accepts local cancellation", async () => {
    vi.mocked(postEventStream).mockResolvedValueOnce("done").mockResolvedValueOnce("aborted");
    const signal = new AbortController().signal;
    await expect(runAgent(agentId, "question", signal, vi.fn())).rejects.toThrow("final result");
    await expect(runAgent(agentId, "question", signal, vi.fn())).resolves.toBe("aborted");
  });
});
