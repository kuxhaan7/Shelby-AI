import ErrorNote from "../components/ErrorNote";
import { Loading, PageHeader } from "../components/ui";
import { useOverview } from "../hooks";
import { formatCents } from "../lib/money";

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div role="group" aria-label={label} className="rounded-2xl border border-line bg-surface p-4">
      <div className="text-xs text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
    </div>
  );
}

const days = (v: number | null) => (v === null ? "-" : v.toFixed(1));

export default function Overview() {
  const overview = useOverview();
  if (overview.isPending) return <Loading />;
  if (overview.isError) return <ErrorNote error={overview.error} onReload={() => overview.refetch()} />;
  const o = overview.data;
  const inPipeline = Object.entries(o.deals_by_stage)
    .filter(([stage]) => stage !== "dead")
    .reduce((sum, [, n]) => sum + n, 0);
  return (
    <section>
      <PageHeader title="Overview" />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Deals in pipeline" value={String(inPipeline)} />
        <Stat label="Pending approvals" value={String(o.pending_approvals)} />
        <Stat label="Open tasks" value={String(o.open_tasks)} />
        <Stat label="Spend today" value={formatCents(o.spend_today_usd)} />
      </div>
      <h2 className="mt-6 mb-2 text-sm font-semibold">Deal review</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Stat label="Closed deals" value={String(o.review.closed_deals)} />
        <Stat label="Avg days lead to contract" value={days(o.review.avg_days_lead_to_contract)} />
        <Stat label="Avg days contract to closing" value={days(o.review.avg_days_contract_to_closing)} />
      </div>
    </section>
  );
}
