import { useState } from "react";
import { Link } from "react-router-dom";
import { useAnalysis, useRefreshAll, useRunAgent } from "../hooks";
import type { Deal } from "../types";
import ErrorNote from "./ErrorNote";
import { btnCls, Field, ghostBtnCls, inputCls } from "./ui";

/** The agent actions valid for the deal's stage (see KIND_RULES): lead, analysis and offer only. */
export default function RunPanel({ deal }: { deal: Deal }) {
  const run = useRunAgent(deal.id);
  const analysis = useAnalysis(deal.id);
  const refresh = useRefreshAll();
  const [summarizing, setSummarizing] = useState(false);
  const [notes, setNotes] = useState("");
  const [missingNotes, setMissingNotes] = useState(false);
  const busy = run.isPending || analysis.isPending;
  const stage = deal.stage;

  return (
    <section aria-label="Agent actions" className="space-y-3">
      <h2 className="text-sm font-semibold">Agent actions</h2>
      <div className="flex flex-wrap gap-2">
        {stage === "lead" && (
          <>
            <button type="button" className={btnCls} disabled={busy} onClick={() => run.mutate({ kind: "call_script" })}>
              Draft call script
            </button>
            <button type="button" className={ghostBtnCls} disabled={busy} onClick={() => setSummarizing(true)}>
              Summarize call
            </button>
          </>
        )}
        {stage === "analysis" && (
          <>
            <button type="button" className={btnCls} disabled={busy} onClick={() => analysis.mutate()}>
              Run analysis
            </button>
            <button type="button" className={ghostBtnCls} disabled={busy} onClick={() => run.mutate({ kind: "deal_analysis" })}>
              Send analysis for approval
            </button>
          </>
        )}
        {stage === "offer" && (
          <button type="button" className={btnCls} disabled={busy} onClick={() => run.mutate({ kind: "offer" })}>
            Draft offer
          </button>
        )}
        {!["lead", "analysis", "offer"].includes(stage) && (
          <p className="text-sm text-muted">No agent works on a deal in this stage.</p>
        )}
      </div>

      {stage === "lead" && summarizing && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!notes.trim()) return setMissingNotes(true);
            setMissingNotes(false);
            run.mutate({ kind: "call_summary", instructions: notes.trim() });
          }}
        >
          <Field label="Call notes" error={missingNotes ? "Add your call notes first." : undefined}>
            <textarea className={inputCls} rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <button type="submit" className={btnCls} disabled={busy}>
            Send notes
          </button>
        </form>
      )}

      {busy && <p className="text-sm text-muted">Working...</p>}
      <ErrorNote error={run.error ?? analysis.error} onReload={() => void refresh()} />
      {run.data && (
        <p className="text-sm">
          Draft ready.{" "}
          <Link className="underline" to={`/approvals/${run.data.id}`}>
            Review approval
          </Link>
        </p>
      )}
      {analysis.data && (
        <pre className="overflow-x-auto rounded-2xl border border-line bg-surface p-3 text-xs">{analysis.data.render}</pre>
      )}
    </section>
  );
}
