// Mirrors shelby/KushEstates/models.py and the /estates route responses, field for field.
// Dates arrive as ISO strings; money is a number or null.

export const STAGES = [
  "lead",
  "analysis",
  "offer",
  "contract",
  "open_title",
  "marketing",
  "showings",
  "assignment",
  "title_clearance",
  "closing",
  "post_close",
] as const;

export type OpenStage = (typeof STAGES)[number];
export type Stage = OpenStage | "dead";
/** The board's column order: the 11 handbook stages, then Dead. */
export const BOARD_STAGES: readonly Stage[] = [...STAGES, "dead"];

export type ExitType = "assignment" | "double_close";
export type RepairLevel = "light" | "medium" | "heavy";
export type BuyerType = "flip" | "rental";

export interface Comp {
  address: string;
  sold_price: number;
  sqft: number;
  distance_mi: number | null;
  sold_date: string | null;
}

export interface Numbers {
  asking_price: number | null;
  arv: number | null;
  repairs: number | null;
  repair_level: RepairLevel | null;
  assignment_fee: number | null;
  buyer_price: number | null;
  subject_sqft: number | null;
  comps: Comp[];
  buyer_type: BuyerType;
}

export interface HistoryEvent {
  at: string;
  actor: string;
  kind: string;
  detail: Record<string, unknown>;
}

export interface Deal {
  id: string;
  version: number;
  workspace: string;
  address: string;
  state: string;
  seller_name: string;
  seller_phone: string;
  motivation: string;
  stage: Stage;
  exit_type: ExitType;
  numbers: Numbers;
  notes: string;
  history: HistoryEvent[];
  dead_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface Check {
  rule: string;
  passed: boolean;
  detail: string;
}

export interface Task {
  id: string;
  version: number;
  workspace: string;
  deal_id: string | null;
  title: string;
  assignee: string;
  due: string | null;
  status: "open" | "done";
  source: "human" | "orchestrator";
  created_at: string;
}

export type ApprovalStatus = "pending" | "approved" | "edited" | "rejected";

export interface Approval {
  id: string;
  version: number;
  workspace: string;
  deal_id: string;
  agent: string;
  kind: string;
  from_stage: Stage;
  target_stage: Stage | null;
  draft: string;
  edited_body: string | null;
  checks: Check[];
  status: ApprovalStatus;
  override_reason: string | null;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface AgentDefinition {
  name: string;
  role_prompt: string;
  model: string | null;
  allowed_tools: string[];
  stages: Stage[];
  default_hash?: string | null;
}

export interface Overview {
  deals_by_stage: Record<Stage, number>;
  pending_approvals: number;
  open_tasks: number;
  spend_today_usd: number;
  review: {
    closed_deals: number;
    avg_days_lead_to_contract: number | null;
    avg_days_contract_to_closing: number | null;
  };
}

/** POST /estates/deals/{id}/analysis: the Analysis dataclass plus the rendered table. */
export interface AnalysisResult {
  arv_comps_avg: number;
  arv_ppsf: number;
  arv: number;
  arv_method: "comps" | "ppsf";
  repairs_base: number;
  repairs_total: number;
  rate: number;
  mao: number;
  max_seller_price: number;
  buyer_profit: number | null;
  buyer_profit_stressed: number | null;
  fee: number | null;
  flags: string[];
  inputs: Record<string, unknown>;
  render: string;
}

/** The kinds POST /estates/deals/{id}/run accepts, and the stage each one runs in. */
export const RUN_KINDS: Record<string, Stage> = {
  call_script: "lead",
  call_summary: "lead",
  deal_analysis: "analysis",
  offer: "offer",
};

export interface ValidationCheck {
  rule: string;
  passed: boolean;
  detail: string;
}

export interface GeoPlace {
  formatted: string;
  lat: number;
  lng: number;
  precise: boolean;
  partial: boolean;
}

/** POST /estates/deals/{id}/validate: Google's view of the address and the Handbook checks on each comp. */
export interface ValidationResult {
  address: { input: string; place: GeoPlace | null };
  comps: { address: string; place: GeoPlace | null; distance_mi: number | null; checks: ValidationCheck[] }[];
  summary: ValidationCheck[];
}

export type ContactOutcome =
  | "reached"
  | "no_answer"
  | "voicemail"
  | "call_back"
  | "not_interested"
  | "wrong_number"
  | "do_not_call";

export interface Contact {
  at: string;
  channel: "human" | "ai";
  outcome: ContactOutcome;
  note: string;
  actor: string;
}

export interface Seller {
  id: string;
  version: number;
  workspace: string;
  address: string;
  phone: string;
  name: string;
  consent: { given_at: string; source: string; ai_calls_ok: boolean; recorded_by: string };
  opted_out_at: string | null;
  last_contact_at: string | null;
  contacts: Contact[];
  deal_id: string | null;
  created_at: string;
  updated_at: string;
}
