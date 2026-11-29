import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useDecide } from "../hooks";
import { stageLabel } from "../lib/money";
import type { Approval } from "../types";
import ErrorNote from "./ErrorNote";
import { btnCls, Field, ghostBtnCls, inputCls } from "./ui";

export default function ApprovalCard({
  approval,
  onReload,
  highlighted = false,
}: {
  approval: Approval;
  onReload: () => void;
  highlighted?: boolean;
}) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (highlighted) ref.current?.scrollIntoView?.({ block: "center" });
  }, [highlighted]);
  const decide = useDecide();
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState(approval.draft);
  const [reason, setReason] = useState("");
  const pending = approval.status === "pending";
  const anyFailed = approval.checks.some((c) => !c.passed);
  const override = reason.trim() ? { override_reason: reason.trim() } : {};
  // The server re-checks an edit on its new text, so only a plain approve is gated here.
  const canApprove = !decide.isPending && (!anyFailed || reason.trim() !== "");

  return (
    <article
      ref={ref}
      aria-current={highlighted ? "true" : undefined}
      className={`rounded-2xl border bg-surface p-4 ${highlighted ? "border-accent ring-2 ring-accent" : "border-line"}`}
    >
      <header className="flex flex-wrap items-center gap-2 text-sm">
        <strong>{approval.kind.replace(/_/g, " ")}</strong>
        <span className="text-muted">by {approval.agent}</span>
        <span className="rounded-full bg-line px-2.5 py-0.5 text-xs font-medium">{approval.status}</span>
        <span className="text-xs text-muted">
          {stageLabel(approval.from_stage)}
          {approval.target_stage && ` to ${stageLabel(approval.target_stage)}`}
        </span>
        <Link className="ml-auto text-xs underline" to={`/deals/${approval.deal_id}`}>
          Open deal
        </Link>
      </header>
      {editing ? (
        <div className="mt-3">
          <Field label="Edited draft">
            <textarea className={`${inputCls} font-mono`} rows={10} value={body} onChange={(e) => setBody(e.target.value)} />
          </Field>
        </div>
      ) : (
        <pre data-testid="draft" className="mt-3 max-h-80 overflow-auto font-sans text-sm whitespace-pre-wrap">
          {approval.edited_body ?? approval.draft}
        </pre>
      )}
      <ul className="mt-3 space-y-1 text-sm" aria-label="Checks">
        {approval.checks.map((c) => (
          <li key={c.rule} className="flex flex-wrap items-center gap-2">
            <span className={`rounded px-2 py-0.5 text-xs font-medium ${c.passed ? "bg-ok/20 text-ok" : "bg-danger/20 text-danger"}`}>
              {c.passed ? "Pass" : "Fail"}
            </span>
            <span>{c.rule.replace(/_/g, " ")}</span>
            {c.detail && <span className="text-muted">{c.detail}</span>}
          </li>
        ))}
      </ul>
      {approval.override_reason && <p className="mt-2 text-xs text-muted">Override: {approval.override_reason}</p>}
      {pending && (
        <div className="mt-4 space-y-3">
          {(anyFailed || editing) && (
            <Field label="Override reason">
              <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
          )}
          <div className="flex flex-wrap gap-2">
            {editing ? (
              <>
                <button
                  type="button"
                  className={btnCls}
                  disabled={decide.isPending || !body.trim()}
                  onClick={() => decide.mutate({ id: approval.id, decision: "edit", edited_body: body, ...override })}
                >
                  Save edit and approve
                </button>
                <button type="button" className={ghostBtnCls} onClick={() => setEditing(false)}>
                  Cancel edit
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className={btnCls}
                  disabled={!canApprove}
                  onClick={() => decide.mutate({ id: approval.id, decision: "approve", ...override })}
                >
                  Approve
                </button>
                <button type="button" className={ghostBtnCls} onClick={() => setEditing(true)}>
                  Edit
                </button>
              </>
            )}
            <button
              type="button"
              className={ghostBtnCls}
              disabled={decide.isPending}
              onClick={() => decide.mutate({ id: approval.id, decision: "reject" })}
            >
              Reject
            </button>
          </div>
        </div>
      )}
      <ErrorNote error={decide.error} onReload={onReload} />
    </article>
  );
}
