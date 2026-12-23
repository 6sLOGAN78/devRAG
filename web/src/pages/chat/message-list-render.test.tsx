import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { toAssistantDetail, toMessage, toSessionDetail, type ChatMessage } from "@/services/chat-service";
import { http } from "@/services/http";
import { useUserStore } from "@/stores/user-store";
import { useWorkspaceStore } from "@/stores/workspace-store";
import { S, chatSetup } from "@/test/chat-page";
import { assistantRow } from "@/test/server-areas/assistants";
import { messageRow, sessionRow } from "@/test/server-areas/chat";
import { MessageList } from "./message-list";

/** Count Markdown renders per message text while keeping the real renderer. */
const renders = vi.hoisted(() => new Map<string, number>());
vi.mock("@/components/markdown-content", async (importActual) => {
  const actual = await importActual<typeof import("@/components/markdown-content")>();
  return { ...actual, MessageMarkdown: (props: Parameters<typeof actual.MessageMarkdown>[0]) => {
    renders.set(props.text, (renders.get(props.text) ?? 0) + 1);
    return actual.MessageMarkdown(props);
  } };
});

describe("streaming re-render scope (R4 WR-02)", () => {
  const adapter = http.defaults.adapter; let context: ReturnType<typeof chatSetup>;
  beforeEach(() => { context = chatSetup(); renders.clear(); });
  afterEach(() => { cleanup(); context.client.clear(); http.defaults.adapter = adapter; useUserStore.getState().reset(); useWorkspaceStore.getState().reset(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("re-renders only the streaming message when a token arrives", () => {
    const assistant = toAssistantDetail(assistantRow(1));
    const rows = [1, 2, 3].map((n) => messageRow(n, { role: "assistant", content: `Past answer ${n} ##0$$`, reference: { chunks: [{ index: 0, doc_name: "a.pdf" }], doc_aggs: [] } }));
    const session = toSessionDetail({ ...sessionRow(), messages: rows, has_earlier: false });
    const streaming = (text: string): ChatMessage => ({ ...toMessage(messageRow(9, { content: text })), id: "local-assistant", reference: { chunks: [], docAggs: [] } });
    // Fresh callbacks and a fresh extra array on every parent render, as Conversation passes them.
    const view = (text: string) => <MemoryRouter><QueryClientProvider client={context.client}>
      <MessageList assistant={assistant} session={session} sessionId={S} extraMessages={[streaming(text)]} streamingMessageId="local-assistant"
        onOpenSource={() => undefined} onFeedback={async () => undefined} />
    </QueryClientProvider></MemoryRouter>;
    const { rerender } = render(view("Strea"));
    expect(screen.getAllByTestId("cite-pill")).toHaveLength(3);
    const past = rows.map((row) => row.content);
    const before = past.map((text) => renders.get(text));
    rerender(view("Stream"));
    rerender(view("Streaming"));
    expect(past.map((text) => renders.get(text))).toEqual(before);
    expect(renders.get("Stream")).toBe(1); expect(renders.get("Streaming")).toBe(1);
    expect(screen.getAllByTestId("feedback-up")).toHaveLength(3);
  });
});
