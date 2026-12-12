import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createAgent, getAgent, isAgentId, listAgents, saveAgent, type AgentDraft, type AgentUpdate } from "@/services/agent-service";
import { ApiError } from "@/services/http";
import { useActiveWorkspace } from "./use-workspaces";

const agentRoot = (tenantId: string | undefined) => ["ws", tenantId, "agents"] as const;
const agentDetailKey = (tenantId: string | undefined, id: string | undefined) => [...agentRoot(tenantId), "detail", id] as const;

function workspaceRequired(tenantId: string | undefined): string {
  if (!tenantId) throw new ApiError({ code: 400, status: 400, message: "Choose a workspace before editing an agent." });
  return tenantId;
}

export function useAgentsRequest(page: number, keywords: string) {
  const tenantId = useActiveWorkspace()?.tenantId;
  return useQuery({
    queryKey: [...agentRoot(tenantId), "list", page, keywords],
    queryFn: ({ signal }) => listAgents(workspaceRequired(tenantId), page, keywords, signal),
    enabled: Boolean(tenantId), retry: false,
    placeholderData: (data, query) => query?.queryKey[1] === tenantId ? keepPreviousData(data) : undefined,
  });
}

export function useAgentRequest(id: string | undefined) {
  const tenantId = useActiveWorkspace()?.tenantId;
  return useQuery({
    queryKey: agentDetailKey(tenantId, id), enabled: Boolean(tenantId) && isAgentId(id), retry: false,
    queryFn: async ({ signal }) => {
      const agent = await getAgent(id!, signal);
      if (agent.tenant_id !== tenantId) throw new ApiError({ code: 404, status: 404, message: "Workflow unavailable in this workspace." });
      return agent;
    },
  });
}

export function useCreateAgent() {
  const tenantId = useActiveWorkspace()?.tenantId;
  const client = useQueryClient();
  return useMutation({
    mutationFn: (draft: AgentDraft) => createAgent(workspaceRequired(tenantId), draft), retry: false,
    onSuccess: (agent) => {
      client.setQueryData(agentDetailKey(agent.tenant_id, agent.id), agent);
      return client.invalidateQueries({ queryKey: [...agentRoot(agent.tenant_id), "list"] });
    },
  });
}

export function useSaveAgent() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, update }: { id: string; update: AgentUpdate }) => saveAgent(id, update), retry: false,
    onSuccess: (agent) => {
      client.setQueryData(agentDetailKey(agent.tenant_id, agent.id), agent);
      return client.invalidateQueries({ queryKey: [...agentRoot(agent.tenant_id), "list"] });
    },
  });
}
