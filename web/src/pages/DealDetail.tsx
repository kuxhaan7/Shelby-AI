import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import DealForm from "../components/DealForm";
import ErrorNote from "../components/ErrorNote";
import HistoryList from "../components/HistoryList";
import MovePanel from "../components/MovePanel";
import RunPanel from "../components/RunPanel";
import ValidatePanel from "../components/ValidatePanel";
import { Loading, PageHeader } from "../components/ui";
import { useDeal } from "../hooks";
import { stageLabel } from "../lib/money";

export default function DealDetail() {
  const { id = "" } = useParams();
  const deal = useDeal(id);
  const [saved, setSaved] = useState(false);
  if (deal.isPending) return <Loading />;
  if (deal.isError) return <ErrorNote error={deal.error} onReload={() => deal.refetch()} />;
  const d = deal.data;
  const reload = () => void deal.refetch();

  return (
    <section>
      <Link className="text-sm text-muted underline" to="/deals">
        Back to deals
      </Link>
      <PageHeader title={d.address}>
        <span className="rounded-full bg-accent px-3 py-1 text-sm font-medium text-accent-fg">{stageLabel(d.stage)}</span>
      </PageHeader>
      <div className="grid gap-8 xl:grid-cols-[2fr_1fr]">
        {/* The key re-seeds the form from the server whenever the deal's version changes (after Reload or a save). */}
        <DealForm
          key={d.version}
          deal={d}
          onReload={reload}
          saved={saved}
          onSaved={() => setSaved(true)}
          onDirty={() => setSaved(false)}
        />
        <div className="bg-surface h-fit space-y-8 rounded-2xl border border-line p-5">
          <RunPanel deal={d} />
          <ValidatePanel dealId={d.id} />
          <MovePanel key={d.version} deal={d} onReload={reload} />
          <HistoryList events={d.history} />
        </div>
      </div>
    </section>
  );
}
