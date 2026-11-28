import type { Deal, ExitType, BuyerType, RepairLevel } from "../types";
import { parseNumber } from "./money";

export interface CompRow {
  address: string;
  sold_price: string;
  sqft: string;
  distance_mi: string;
  sold_date: string;
}

export interface FormState {
  address: string;
  state: string;
  seller_name: string;
  seller_phone: string;
  motivation: string;
  exit_type: ExitType;
  notes: string;
  asking_price: string;
  arv: string;
  repairs: string;
  repair_level: RepairLevel | "";
  assignment_fee: string;
  buyer_price: string;
  subject_sqft: string;
  buyer_type: BuyerType;
  comps: CompRow[];
}

export const MONEY_FIELDS = [
  ["asking_price", "Asking price"],
  ["arv", "ARV"],
  ["repairs", "Repairs"],
  ["assignment_fee", "Assignment fee"],
  ["buyer_price", "Buyer price"],
  ["subject_sqft", "Subject sqft"],
] as const;

export const BLANK_COMP: CompRow = { address: "", sold_price: "", sqft: "", distance_mi: "", sold_date: "" };

const text = (n: number | null) => (n === null ? "" : String(n));

export function fromDeal(d: Deal): FormState {
  const n = d.numbers;
  return {
    address: d.address,
    state: d.state,
    seller_name: d.seller_name,
    seller_phone: d.seller_phone,
    motivation: d.motivation,
    exit_type: d.exit_type,
    notes: d.notes,
    asking_price: text(n.asking_price),
    arv: text(n.arv),
    repairs: text(n.repairs),
    repair_level: n.repair_level ?? "",
    assignment_fee: text(n.assignment_fee),
    buyer_price: text(n.buyer_price),
    subject_sqft: text(n.subject_sqft),
    buyer_type: n.buyer_type,
    comps: n.comps.map((c) => ({
      address: c.address,
      sold_price: String(c.sold_price),
      sqft: String(c.sqft),
      distance_mi: text(c.distance_mi),
      sold_date: c.sold_date ?? "",
    })),
  };
}

export type Errors = Record<string, string>;
export type Built = { ok: true; body: Record<string, unknown> } | { ok: false; errors: Errors };

/** Turn the form into a PATCH body. Money text becomes a number or an inline error; nothing is sent on error. */
export function buildPatch(f: FormState, expectedVersion: number): Built {
  const errors: Errors = {};
  if (!f.address.trim()) errors.address = "Address is required.";
  if (!f.state.trim()) errors.state = "State is required.";

  const numbers: Record<string, unknown> = { buyer_type: f.buyer_type };
  if (f.repair_level) numbers.repair_level = f.repair_level;
  for (const [key] of MONEY_FIELDS) {
    const parsed = parseNumber(f[key]);
    if (!parsed.ok) errors[key] = parsed.message;
    else if (parsed.value !== undefined) numbers[key] = parsed.value;
  }

  const comps: Record<string, unknown>[] = [];
  f.comps.forEach((row, i) => {
    if (Object.values(row).every((v) => v.trim() === "")) return;
    const comp: Record<string, unknown> = { address: row.address.trim() };
    if (!row.address.trim()) errors[`comps.${i}.address`] = "Address is required.";
    for (const key of ["sold_price", "sqft"] as const) {
      const p = parseNumber(row[key]);
      if (!p.ok) errors[`comps.${i}.${key}`] = p.message;
      else if (p.value === undefined || p.value <= 0) errors[`comps.${i}.${key}`] = "Enter a number above zero.";
      else comp[key] = p.value;
    }
    const dist = parseNumber(row.distance_mi);
    if (!dist.ok) errors[`comps.${i}.distance_mi`] = dist.message;
    else if (dist.value !== undefined) comp.distance_mi = dist.value;
    if (row.sold_date) comp.sold_date = row.sold_date;
    comps.push(comp);
  });
  numbers.comps = comps;

  if (Object.keys(errors).length) return { ok: false, errors };
  return {
    ok: true,
    body: {
      expected_version: expectedVersion,
      address: f.address.trim(),
      state: f.state.trim(),
      seller_name: f.seller_name,
      seller_phone: f.seller_phone,
      motivation: f.motivation,
      exit_type: f.exit_type,
      notes: f.notes,
      numbers,
    },
  };
}
