import { useState } from "react";
import DealCard from "../components/DealCard";
import ErrorNote from "../components/ErrorNote";
import NewDealForm from "../components/NewDealForm";
import { btnCls, Loading, PageHeader } from "../components/ui";
import { useDeals, useTasks } from "../hooks";
import { stageLabel } from "../lib/money";
import { BOARD_STAGES, type Task } from "../types";

/** The open task due soonest (no due date sorts last) for each deal. */
function nextTasks(tasks: Task[]): Map<string, Task> {
  const best = new Map<string, Task>();
  for (const t of tasks) {
    if (t.status !== "open" || !t.deal_id) continue;
    const cur = best.get(t.deal_id);
    const key = (x: Task) => `${x.due ?? "9999-12-31"}|${x.created_at}`;
    if (!cur || key(t) < key(cur)) best.set(t.deal_id, t);
  }
  return best;
}

export default function Deals() {
  const deals = useDeals();
  const tasks = useTasks();
  const [adding, setAdding] = useState(false);
  const next = nextTasks(tasks.data ?? []);

  return (
    <section>
      <PageHeader title="Deals">
        <button type="button" className={btnCls} onClick={() => setAdding(true)}>
          New deal
        </button>
      </PageHeader>
      {adding && <NewDealForm onDone={() => setAdding(false)} />}
      {deals.isPending && <Loading />}
      {deals.isError && <ErrorNote error={deals.error} onReload={() => deals.refetch()} />}
      {deals.data && (
        <>
          {deals.data.length === 0 && <p className="mb-3 text-sm text-muted">No deals yet. Add the first one with New deal.</p>}
          <div className="flex gap-3 overflow-x-auto pb-4">
            {BOARD_STAGES.map((stage) => {
              const inStage = deals.data.filter((d) => d.stage === stage);
              return (
                <section
                  key={stage}
                  aria-label={stageLabel(stage)}
                  className="w-64 shrink-0 rounded-2xl border border-line bg-surface p-2"
                >
                  <h2 className="mb-2 px-1 text-sm font-semibold">{stageLabel(stage)}</h2>
                  <div className="space-y-2">
                    {inStage.map((d) => (
                      <DealCard key={d.id} deal={d} nextTask={next.get(d.id)} />
                    ))}
                  </div>
                </section>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
