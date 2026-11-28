export class ApiError extends Error {
  constructor(
    public status: number,
    public body: unknown,
  ) {
    super(`HTTP ${status}`);
    this.name = "ApiError";
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  if (init.body !== undefined && init.body !== null && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  // Dev only: Vite replaces import.meta.env.DEV with false in a production build, so this
  // branch (and the token it reads) is removed from the bundle.
  if (import.meta.env.DEV && import.meta.env.VITE_OWNER_TOKEN) {
    headers.set("Authorization", `Bearer ${import.meta.env.VITE_OWNER_TOKEN}`);
  }
  const response = await fetch(path, { ...init, headers, credentials: "same-origin" });
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) throw new ApiError(response.status, body);
  return body as T;
}

function field(err: unknown, status: number, key: string): unknown {
  if (!(err instanceof ApiError) || err.status !== status) return undefined;
  const body = err.body;
  return typeof body === "object" && body !== null ? (body as Record<string, unknown>)[key] : undefined;
}

/** A 409 from an optimistic-lock update: the version the record has now, or null if this is not that error. */
export function currentVersion(err: unknown): number | null {
  const v = field(err, 409, "current_version");
  return typeof v === "number" ? v : null;
}

export function isVersionConflict(err: unknown): boolean {
  return currentVersion(err) !== null;
}

/** A 409 from a failed stage check: the list of checks, or an empty list. */
export function failedChecks(err: unknown): unknown[] {
  const c = field(err, 409, "checks");
  return Array.isArray(c) ? c : [];
}

export interface ValidationIssue {
  loc: (string | number)[];
  msg: string;
  type: string;
}

/** A 422 body is {detail: "Invalid request.", errors: [{loc, msg, type}]}. */
export function validationErrors(err: unknown): ValidationIssue[] {
  const e = field(err, 422, "errors");
  return Array.isArray(e) ? (e as ValidationIssue[]) : [];
}

/** A 503 means the server has no database configured. */
export function isDatabaseUnavailable(err: unknown): boolean {
  return err instanceof ApiError && err.status === 503;
}
