import { Link } from "react-router-dom";
import { formatUsd, stageLabel } from "../lib/money";
import type { Deal, Task } from "../types";

export default function DealCard({ deal, nextTask }: { deal: Deal; nextTask?: Task }) {
  const fee = deal.numbers.assignment_fee;
  return (
    <article className="rounded-xl border border-line bg-surface p-3 text-sm transition hover:-translate-y-0.5">
      <Link className="font-medium underline-offset-2 hover:underline" to={`/deals/${deal.id}`}>
        {deal.address}
      </Link>
      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
        <span>{stageLabel(deal.stage)}</span>
        {fee !== null && <span className="rounded bg-ok/20 px-2 py-0.5 font-medium text-ok">{formatUsd(fee)} fee</span>}
      </div>
      <p className="mt-2 text-xs">{nextTask ? `Next: ${nextTask.title} (${nextTask.assignee})` : "No open task"}</p>
    </article>
  );
}
