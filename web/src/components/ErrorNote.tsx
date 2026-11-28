import { ApiError, isDatabaseUnavailable, isVersionConflict, validationErrors } from "../api";
import type { Check } from "../types";
import { ghostBtnCls } from "./ui";

export function errorMessage(err: unknown): string {
  if (isDatabaseUnavailable(err)) return "The KushEstates database is not configured.";
  if (err instanceof ApiError) {
    const body = err.body as { detail?: unknown; checks?: Check[] } | null;
    const issues = validationErrors(err);
    if (issues.length) {
      return issues.map((i) => `${i.loc.filter((p) => p !== "body").join(".")}: ${i.msg}`).join("; ");
    }
    if (Array.isArray(body?.checks) && body.checks.length) {
      const failed = body.checks.filter((c) => !c.passed).map((c) => `${c.rule}${c.detail ? ` (${c.detail})` : ""}`);
      return `Checks failed: ${failed.join(", ")}. Enter an override reason to proceed.`;
    }
    if (typeof body?.detail === "string") return body.detail;
  }
  return "Something went wrong. Try again.";
}

/** One place for every mutation or query error. A version conflict offers a Reload that refetches. */
export default function ErrorNote({ error, onReload }: { error: unknown; onReload?: () => void }) {
  if (!error) return null;
  if (isVersionConflict(error)) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-danger">
        <span>This changed elsewhere. Reload to continue.</span>
        {onReload && (
          <button type="button" className={ghostBtnCls} onClick={onReload}>
            Reload
          </button>
        )}
      </div>
    );
  }
  return (
    <p role="alert" className="text-sm text-danger">
      {errorMessage(error)}
    </p>
  );
}
