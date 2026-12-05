import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type {
  AgentDefinition,
  AnalysisResult,
  ValidationResult,
  Approval,
  Deal,
  ContactOutcome,
  Overview,
  Seller,
  Stage,
  Task,
} from "./types";

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const useOverview = () =>
  useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/estates/overview") });

export const useDeals = () =>
  useQuery({ queryKey: ["deals"], queryFn: () => api<Deal[]>("/estates/deals") });

export const useDeal = (id: string) =>
  useQuery({ queryKey: ["deals", id], queryFn: () => api<Deal>(`/estates/deals/${id}`) });

export const useTasks = () =>
  useQuery({ queryKey: ["tasks"], queryFn: () => api<Task[]>("/estates/tasks") });

export const useApprovals = () =>
  useQuery({ queryKey: ["approvals"], queryFn: () => api<Approval[]>("/estates/approvals") });

export const useAgents = () =>
  useQuery({ queryKey: ["agents"], queryFn: () => api<AgentDefinition[]>("/estates/agents") });

export const useSellers = () =>
  useQuery({ queryKey: ["sellers"], queryFn: () => api<Seller[]>("/estates/sellers") });

const KEYS = ["sellers", "deals", "tasks", "approvals", "overview"];

/** Refetches everything the dashboard shows; the Reload button after a conflict uses it. */
export function useRefreshAll() {
  const client = useQueryClient();
  return () => Promise.all(KEYS.map((key) => client.invalidateQueries({ queryKey: [key] })));
}

/** A mutation that refreshes deals, tasks, approvals and the overview once it succeeds. */
function useEstatesMutation<V, R>(fn: (v: V) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => Promise.all(KEYS.map((key) => client.invalidateQueries({ queryKey: [key] }))),
  });
}

export const useCreateDeal = () =>
  useEstatesMutation((body: Record<string, unknown>) => api<Deal>("/estates/deals", json("POST", body)));

export const usePatchDeal = (id: string) =>
  useEstatesMutation((body: Record<string, unknown>) => api<Deal>(`/estates/deals/${id}`, json("PATCH", body)));

export const useMoveDeal = (id: string) =>
  useEstatesMutation((body: { stage: Stage; reason: string; expected_version: number }) =>
    api<Deal>(`/estates/deals/${id}/move`, json("POST", body)),
  );

export const useRunAgent = (id: string) =>
  useEstatesMutation((body: { kind: string; instructions?: string }) =>
    api<Approval>(`/estates/deals/${id}/run`, json("POST", body)),
  );

export const useAnalysis = (id: string) =>
  useMutation({ mutationFn: () => api<AnalysisResult>(`/estates/deals/${id}/analysis`, { method: "POST" }) });

export const useValidateDeal = (id: string) =>
  useMutation({ mutationFn: () => api<ValidationResult>(`/estates/deals/${id}/validate`, { method: "POST" }) });

export const useCreateTask = () =>
  useEstatesMutation((body: { title: string; assignee: string; deal_id?: string; due?: string }) =>
    api<Task>("/estates/tasks", json("POST", body)),
  );

export const usePatchTask = () =>
  useEstatesMutation(({ id, ...body }: { id: string; expected_version: number; status: "open" | "done" }) =>
    api<Task>(`/estates/tasks/${id}`, json("PATCH", body)),
  );

/** A refused decision (already decided, stale) leaves the lists out of date, so it refreshes them too. */
export function useDecide() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; decision: "approve" | "edit" | "reject"; edited_body?: string; override_reason?: string }) =>
      api<Approval>(`/estates/approvals/${id}/decision`, json("POST", body)),
    onSettled: () => Promise.all(KEYS.map((key) => client.invalidateQueries({ queryKey: [key] }))),
  });
}

export const useAsk = () =>
  useMutation({
    mutationFn: (content: string) =>
      api<{ reply: string }>("/chat", json("POST", { messages: [{ role: "user", content }] })),
  });

export interface NewSeller {
  address: string;
  phone: string;
  name: string;
  consent_given_at: string;
  consent_source: string;
  ai_calls_ok: boolean;
}

export const useCreateSeller = () =>
  useEstatesMutation((body: NewSeller) => api<Seller>("/estates/sellers", json("POST", body)));

export const useLogContact = () =>
  useEstatesMutation(({ id, ...body }: { id: string; expected_version: number; outcome: ContactOutcome; note: string }) =>
    api<Seller>(`/estates/sellers/${id}/contacts`, json("POST", body)),
  );

export const useOptOut = () =>
  useEstatesMutation(({ id, expected_version }: { id: string; expected_version: number }) =>
    api<Seller>(`/estates/sellers/${id}/opt-out`, json("POST", { expected_version })),
  );

export const useSellerToDeal = () =>
  useEstatesMutation(({ id, expected_version }: { id: string; expected_version: number }) =>
    api<{ seller: Seller; deal: { id: string } }>(`/estates/sellers/${id}/to-deal`, json("POST", { expected_version })),
  );
