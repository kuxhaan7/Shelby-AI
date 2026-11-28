export type Parsed = { ok: true; value: number | undefined } | { ok: false; message: string };

const PLAIN_NUMBER = /^\d+(\.\d+)?$/;

/** Plain non-negative number text to a number; blank is "not set". Currency text is rejected, never cleaned up. */
export function parseNumber(text: string): Parsed {
  const t = text.trim();
  if (t === "") return { ok: true, value: undefined };
  if (!PLAIN_NUMBER.test(t)) {
    return { ok: false, message: "Enter a plain number such as 320000 (no $, commas or letters)." };
  }
  return { ok: true, value: Number(t) };
}

export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "-";
  return value.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

/** Dollars and cents, for small amounts such as daily LLM spend. */
export function formatCents(value: number): string {
  return value.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function stageLabel(stage: string): string {
  const words = stage.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
