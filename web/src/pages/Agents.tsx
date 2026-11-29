import ErrorNote from "../components/ErrorNote";
import { Empty, Loading, PageHeader } from "../components/ui";
import { useAgents } from "../hooks";
import { stageLabel } from "../lib/money";

export default function Agents() {
  const agents = useAgents();
  return (
    <section>
      <PageHeader title="Agents" />
      {agents.isPending && <Loading />}
      {agents.isError && <ErrorNote error={agents.error} onReload={() => agents.refetch()} />}
      {agents.data?.length === 0 && <Empty>No agents are defined.</Empty>}
      <div className="grid gap-3 md:grid-cols-2">
        {agents.data?.map((a) => (
          <article key={a.name} className="rounded-2xl border border-line bg-surface p-4">
            <h2 className="font-semibold">{a.name}</h2>
            <dl className="mt-2 space-y-2 text-sm">
              <div>
                <dt className="text-xs text-muted">Stages</dt>
                <dd>{a.stages.map(stageLabel).join(", ")}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Model</dt>
                <dd>{a.model ?? "Default model"}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Tools</dt>
                <dd className="flex flex-wrap gap-1">
                  {a.allowed_tools.map((t) => (
                    <code key={t} className="rounded-md bg-line px-1.5 py-0.5 text-xs">
                      {t}
                    </code>
                  ))}
                </dd>
              </div>
            </dl>
          </article>
        ))}
      </div>
    </section>
  );
}
