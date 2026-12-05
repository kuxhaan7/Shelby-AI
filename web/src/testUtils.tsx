import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import type { Approval, Deal, Seller, Task } from "./types";

export interface Call {
  method: string;
  path: string;
  body: unknown;
}
export interface Reply {
  status?: number;
  json?: unknown;
}
type Handler = Reply | ((call: Call) => Reply);

/** Stub fetch. Routes are keyed "METHOD /path" (query string ignored); anything else is a 404. */
export function mockApi(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      const path = input.split("?")[0];
      const call = { method, path, body: init.body ? JSON.parse(String(init.body)) : undefined };
      calls.push(call);
      const handler = routes[`${method} ${path}`];
      const reply = typeof handler === "function" ? handler(call) : (handler ?? { status: 404, json: { detail: "Not found." } });
      return new Response(JSON.stringify(reply.json ?? null), { status: reply.status ?? 200 });
    }),
  );
  return calls;
}

export function renderAt(ui: ReactElement, route = "/", path = "*") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path={path} element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

export function makeDeal(over: Partial<Deal> = {}): Deal {
  return {
    id: "d1",
    version: 1,
    workspace: "kushestates",
    address: "12 Oak St",
    state: "NJ",
    seller_name: "Pat",
    seller_phone: "",
    motivation: "",
    stage: "lead",
    exit_type: "assignment",
    numbers: {
      asking_price: null,
      arv: null,
      repairs: null,
      repair_level: null,
      assignment_fee: null,
      buyer_price: null,
      subject_sqft: null,
      comps: [],
      buyer_type: "flip",
    },
    notes: "",
    history: [],
    dead_reason: null,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-01T10:00:00Z",
    ...over,
  };
}

export function makeTask(over: Partial<Task> = {}): Task {
  return {
    id: "t1",
    version: 1,
    workspace: "kushestates",
    deal_id: "d1",
    title: "Call the seller",
    assignee: "kushaan",
    due: null,
    status: "open",
    source: "orchestrator",
    created_at: "2026-11-01T10:00:00Z",
    ...over,
  };
}

export function makeApproval(over: Partial<Approval> = {}): Approval {
  return {
    id: "a1",
    version: 1,
    workspace: "kushestates",
    deal_id: "d1",
    agent: "dodo",
    kind: "offer",
    from_stage: "offer",
    target_stage: "contract",
    draft: "Dear Pat, we offer $200,000.",
    edited_body: null,
    checks: [{ rule: "no_guarantees", passed: true, detail: "" }],
    status: "pending",
    override_reason: null,
    decided_by: null,
    decided_at: null,
    created_at: "2026-11-02T10:00:00Z",
    ...over,
  };
}

export function makeSeller(over: Partial<Seller> = {}): Seller {
  return {
    id: "s1",
    version: 1,
    workspace: "kushestates",
    address: "12 Oak St, Newark, NJ",
    phone: "+19735550142",
    name: "Pat",
    consent: { given_at: "2026-11-20", source: "verbal on the first call", ai_calls_ok: true, recorded_by: "kushaan" },
    opted_out_at: null,
    last_contact_at: null,
    contacts: [],
    deal_id: null,
    created_at: "2026-11-20T10:00:00Z",
    updated_at: "2026-11-20T10:00:00Z",
    ...over,
  };
}
