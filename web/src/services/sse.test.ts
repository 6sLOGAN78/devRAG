import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setAuthorization, removeAuthorization } from "@/utils/authorization";
import { waitUntil } from "@/test/wait-until";
import { purgeSession } from "./http";
import { MAX_EVENT_BYTES, postEventStream } from "./sse";

vi.mock("./http", async () => ({ ...await vi.importActual<typeof import("./http")>("./http"), purgeSession: vi.fn() }));
const encoder = new TextEncoder();
const done = "data: [DONE]\n\n";
let fetchMock = vi.fn();
let cancel = vi.fn();
function reply(chunks: string[], close = true, headers = { "content-type": "text/event-stream" }) {
  return new Response(new ReadableStream({ start(c) { chunks.forEach((s) => c.enqueue(encoder.encode(s))); if (close) c.close(); }, cancel }), { headers });
}
function run(extra = {}) { return postEventStream({ url: "/api/v1/chat/completions", body: { tenant_id: "t" }, onFrame: vi.fn(), ...extra }); }

beforeEach(() => { fetchMock = vi.fn(); cancel = vi.fn(); vi.stubGlobal("fetch", fetchMock); setAuthorization("current"); vi.mocked(purgeSession).mockClear(); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); removeAuthorization(); });

describe("authenticated POST event stream", () => {
  it("posts JSON with the current token in a header and credentials", async () => {
    fetchMock.mockResolvedValue(reply([done])); await run();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/chat/completions", expect.objectContaining({ method: "POST", credentials: "same-origin", body: '{"tenant_id":"t"}', headers: expect.objectContaining({ Authorization: "Bearer current", Accept: "text/event-stream" }) }));
  });
  it("handles a frame split anywhere", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply(["da", 'ta: {"a":', "1}\n", "\n", done]));
    await expect(run({ onFrame })).resolves.toBe("done"); expect(onFrame).toHaveBeenCalledWith({ a: 1 });
  });
  it("decodes UTF-8 characters split across individual byte chunks", async () => {
    const onFrame = vi.fn();
    const bytes = encoder.encode('data: {"answer":"你好"}\n\n' + done);
    fetchMock.mockResolvedValue(new Response(new ReadableStream({ start(c) { for (const byte of bytes) c.enqueue(Uint8Array.of(byte)); c.close(); } }), { headers: { "content-type": "text/event-stream" } }));
    await run({ onFrame }); expect(onFrame).toHaveBeenCalledWith({ answer: "你好" });
  });
  it("handles CRLF split between chunks", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply(['data: {"a":1}\r', "\n\r", "\n", done]));
    await run({ onFrame }); expect(onFrame).toHaveBeenCalledTimes(1);
  });
  it("ignores comment frames", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply([": ping\n\n", done])); await run({ onFrame }); expect(onFrame).not.toHaveBeenCalled();
  });
  it("joins multi-line event data", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply(['data: {"a":\ndata: 2}\n\n', done])); await run({ onFrame }); expect(onFrame).toHaveBeenCalledWith({ a: 2 });
  });
  it("reads multiple events from one chunk", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply(["data: 1\n\ndata: 2\n\n" + done])); await run({ onFrame }); expect(onFrame.mock.calls).toEqual([[1], [2]]);
  });
  it("bounds incomplete frames without limiting the total stream size", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply(["data: 1\n\n".repeat(100) + done]));
    await run({ maxBufferBytes: 32, onFrame }); expect(onFrame).toHaveBeenCalledTimes(100);
  });
  it("delivers a final frame at the server's RAPTOR reference bounds with the default cap (R4 WR-01)", async () => {
    // top_n <= 30 cited chunks, each a RAPTOR summary with MAX_LEAVES_PER_SUMMARY = 200 leaves of 512 CJK characters.
    const position = { page: 12, x0: 100, top: 200, x1: 500, bottom: 220 };
    const leaf = (n: number) => ({ chunk_id: n.toString(16).padStart(32, "0"), doc_id: "d".repeat(32), doc_name: "报告".repeat(40) + ".pdf", dataset_id: "k".repeat(32),
      content: "检索增强生成".repeat(86).slice(0, 512), positions: Array.from({ length: 10 }, () => position), page_sizes: { 12: [595.0, 842.0] } });
    const chunks = Array.from({ length: 30 }, (_, index) => ({ index, ...leaf(index), summary_level: 1, source_leaves: Array.from({ length: 200 }, (_, n) => leaf(index * 200 + n)) }));
    const wire = `data: ${JSON.stringify({ code: 0, message: "", data: { answer: "答案##0$$", reference: { chunks, doc_aggs: [] }, final: true } })}\n\n`;
    const bytes = encoder.encode(wire);
    expect(bytes.byteLength).toBeGreaterThan(8 * 1048576);
    const pieces: Uint8Array[] = []; for (let at = 0; at < bytes.byteLength; at += 65536) pieces.push(bytes.subarray(at, at + 65536));
    const onFrame = vi.fn();
    fetchMock.mockResolvedValue(new Response(new ReadableStream({ start(c) { pieces.forEach((piece) => c.enqueue(piece)); c.enqueue(encoder.encode(done)); c.close(); } }), { headers: { "content-type": "text/event-stream" } }));
    await expect(run({ onFrame })).resolves.toBe("done");
    expect(onFrame).toHaveBeenCalledOnce(); expect(onFrame.mock.calls[0]![0].data.reference.chunks).toHaveLength(30);
    expect(onFrame.mock.calls[0]![0].data.reference.chunks[29].source_leaves).toHaveLength(200); expect(bytes.byteLength).toBeLessThan(MAX_EVENT_BYTES);
  });
  it("still rejects one event larger than the default cap", async () => {
    const piece = encoder.encode("x".repeat(1048576)); const count = Math.ceil(MAX_EVENT_BYTES / piece.byteLength) + 1;
    fetchMock.mockResolvedValue(new Response(new ReadableStream({ start(c) { c.enqueue(encoder.encode("data: ")); for (let i = 0; i < count; i += 1) c.enqueue(piece); c.close(); }, cancel }), { headers: { "content-type": "text/event-stream" } }));
    await expect(run()).rejects.toMatchObject({ kind: "network" }); expect(cancel).toHaveBeenCalled();
  });
  it("stops dispatching after DONE", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply([done + "data: 2\n\n"])); await run({ onFrame }); expect(onFrame).not.toHaveBeenCalled();
  });
  it("ignores non-JSON event data", async () => {
    const onFrame = vi.fn(); fetchMock.mockResolvedValue(reply(["data: nope\n\n", done])); await run({ onFrame }); expect(onFrame).not.toHaveBeenCalled();
  });
  it("cancels a reader aborted mid-frame", async () => {
    const controller = new AbortController(); fetchMock.mockResolvedValue(reply(['data: {"a":'], false));
    const pending = run({ signal: controller.signal }); await waitUntil(() => fetchMock.mock.calls.length > 0); controller.abort();
    await expect(pending).resolves.toBe("aborted"); expect(cancel).toHaveBeenCalled();
  });
  it("purges a 401 carrying the current token", async () => {
    fetchMock.mockResolvedValue(new Response('{"code":401,"data":null}', { status: 401 })); await expect(run()).rejects.toMatchObject({ status: 401 }); expect(purgeSession).toHaveBeenCalledOnce();
  });
  it("does not purge a stale-token 401", async () => {
    fetchMock.mockImplementation(async () => { setAuthorization("replacement"); return new Response("{}", { status: 401 }); });
    await expect(run()).rejects.toMatchObject({ status: 401 }); expect(purgeSession).not.toHaveBeenCalled();
  });
  it("preserves the 401 even when session purge aborts the owning turn", async () => {
    const controller = new AbortController(); vi.mocked(purgeSession).mockImplementationOnce(() => controller.abort());
    fetchMock.mockResolvedValue(new Response('{"code":401,"data":null}', { status: 401 }));
    await expect(run({ signal: controller.signal })).rejects.toMatchObject({ status: 401 });
  });
  it("preserves the typed JSON reason on a refusal", async () => {
    fetchMock.mockResolvedValue(new Response('{"code":409,"data":{"reason":"turn_busy"}}', { status: 409 })); await expect(run()).rejects.toMatchObject({ status: 409, data: { reason: "turn_busy" } });
  });
  it("refuses the wrong successful content type", async () => {
    fetchMock.mockResolvedValue(reply([done], true, { "content-type": "application/json" })); await expect(run()).rejects.toMatchObject({ kind: "network" });
  });
  it("refuses cross-origin URLs before fetch", async () => {
    await expect(run({ url: "https://attacker.invalid/stream" })).rejects.toMatchObject({ kind: "network" }); expect(fetchMock).not.toHaveBeenCalled();
  });
  it("fails an idle stream with a timeout kind", async () => {
    vi.useFakeTimers(); fetchMock.mockResolvedValue(reply([], false)); const pending = run({ idleMs: 100 });
    const checked = expect(pending).rejects.toMatchObject({ kind: "timeout" }); await vi.advanceTimersByTimeAsync(101); await checked; expect(cancel).toHaveBeenCalled();
  });
  it.each(["data: " + "x".repeat(300), "nonsense".repeat(50)])("bounds huge incomplete lines", async (line) => {
    fetchMock.mockResolvedValue(reply([line], false)); await expect(run({ maxBufferBytes: 128 })).rejects.toMatchObject({ kind: "network" }); expect(cancel).toHaveBeenCalled();
  });
  it("fails a truncated stream without DONE", async () => {
    fetchMock.mockResolvedValue(reply(['data: {"a":1}\n\n'])); await expect(run()).rejects.toMatchObject({ kind: "network" });
  });
});
