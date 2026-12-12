import { agentCompletionsPath, agentPath, agentsPath } from "@/constants/api-paths";
import type { components } from "@/interfaces/openapi";
import { ApiError, request } from "./http";
import { asRecord, clampWhole } from "./mapping";
import { postEventStream } from "./sse";

type Schemas = components["schemas"];
export type AgentDetail = Schemas["AgentDetail"];
export type AgentView = Schemas["AgentView"];
export type WorkflowDefinition = AgentDetail["dsl"];
export type AgentDraft = Pick<AgentView, "title" | "description" | "permission"> & { dsl?: WorkflowDefinition };
export type AgentUpdate = Partial<AgentDraft> & Pick<AgentView, "revision">;
export type AgentRunEvent = Omit<Schemas["AgentRunEvent"], "data"> & {
  data: Schemas["AgentRunEvent"]["data"] & { sequence: number };
};
export const AGENT_PAGE_SIZE = 20;
export const isAgentId = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);

export function listAgents(tenantId: string, page: number, keywords: string, signal?: AbortSignal) {
  return request<Schemas["Page_AgentView_"]>({
    url: agentsPath, method: "GET", signal,
    params: { tenant_id: tenantId, page: clampWhole(page, 1, 1_000_000), page_size: AGENT_PAGE_SIZE, keywords: keywords.slice(0, 255) },
  }, { silent: true });
}

export function getAgent(id: string, signal?: AbortSignal) {
  return request<AgentDetail>({ url: agentPath(id), method: "GET", signal }, { silent: true });
}

export function createAgent(tenantId: string, draft: AgentDraft) {
  return request<AgentDetail>({ url: agentsPath, method: "POST", data: { ...draft, tenant_id: tenantId } }, { silent: true });
}

export function saveAgent(id: string, draft: AgentUpdate) {
  return request<AgentDetail>({ url: agentPath(id), method: "PUT", data: draft }, { silent: true });
}

const eventKinds = new Set(["workflow_started", "node_started", "node_finished", "message", "workflow_finished", "waiting_for_user"]);

export function decodeAgentEvent(frame: unknown): AgentRunEvent | undefined {
  const envelope = asRecord(frame);
  const event = asRecord(envelope.data);
  const { type, message_id, session_id, created_at } = event;
  const data = asRecord(event.data);
  if (envelope.code !== 0 || typeof type !== "string" || !eventKinds.has(type) ||
      !isAgentId(message_id) || !isAgentId(session_id) || typeof created_at !== "number" || !Number.isFinite(created_at)) return;
  if (typeof data.sequence !== "number" || !Number.isSafeInteger(data.sequence) || data.sequence <= 0) return;
  return { type, message_id, session_id, created_at, data: { ...data, sequence: data.sequence } };
}

export async function runAgent(
  id: string,
  message: string,
  signal: AbortSignal,
  onEvent: (event: AgentRunEvent) => void,
) {
  let identity: AgentRunEvent | undefined;
  let sequence = 0;
  let finished = false;
  const result = await postEventStream({
    url: agentCompletionsPath, body: { agent_id: id, message, stream: true }, signal,
    onFrame(frame) {
      const event = decodeAgentEvent(frame);
      if (!event || finished || event.data.sequence <= sequence) return;
      if (identity && (identity.message_id !== event.message_id || identity.session_id !== event.session_id)) return;
      if (!identity && event.type !== "workflow_started") return;
      identity ??= event;
      sequence = event.data.sequence;
      finished = event.type === "workflow_finished";
      onEvent(event);
    },
  });
  if (result === "done" && !finished) {
    throw new ApiError({ code: -1, status: 0, kind: "network", message: "The workflow did not send a final result." });
  }
  return result;
}
