import type { HistoryEvent } from "../types";

function summary(detail: Record<string, unknown>): string {
  return Object.entries(detail)
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(", ");
}

export default function HistoryList({ events }: { events: HistoryEvent[] }) {
  return (
    <section aria-label="History">
      <h2 className="mb-2 text-sm font-semibold">History</h2>
      {events.length === 0 ? (
        <p className="text-sm text-muted">No history yet.</p>
      ) : (
        <ol className="space-y-2">
          {[...events].reverse().map((e, i) => (
            <li key={i} className="rounded-2xl border border-line bg-surface p-2 text-sm">
              <div className="flex flex-wrap gap-2">
                <strong>{e.kind.replace(/_/g, " ")}</strong>
                <span className="text-muted">
                  {e.actor} - {new Date(e.at).toLocaleString()}
                </span>
              </div>
              {Object.keys(e.detail).length > 0 && <div className="text-xs text-muted">{summary(e.detail)}</div>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
