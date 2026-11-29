import { useState } from "react";
import { Link } from "react-router-dom";
import ErrorNote from "../components/ErrorNote";
import { btnCls, Empty, Field, ghostBtnCls, inputCls, Loading, PageHeader } from "../components/ui";
import { useCreateTask, usePatchTask, useRefreshAll, useTasks } from "../hooks";
import type { Task } from "../types";

function Row({ task }: { task: Task }) {
  const patch = usePatchTask();
  const refresh = useRefreshAll();
  const done = task.status === "done";
  return (
    <li className="flex flex-wrap items-center gap-3 rounded-2xl border border-line bg-surface p-3">
      <div className="min-w-0 flex-1">
        <div className={done ? "text-muted line-through" : ""}>{task.title}</div>
        <div className="text-xs text-muted">
          {task.assignee}
          {task.due && ` - due ${task.due}`}
          {task.deal_id && (
            <>
              {" - "}
              <Link className="underline" to={`/deals/${task.deal_id}`}>
                Deal
              </Link>
            </>
          )}
        </div>
        <ErrorNote error={patch.error} onReload={() => void refresh()} />
      </div>
      <button
        type="button"
        className={ghostBtnCls}
        disabled={patch.isPending}
        aria-label={`${done ? "Reopen" : "Mark done"}: ${task.title}`}
        onClick={() => patch.mutate({ id: task.id, expected_version: task.version, status: done ? "open" : "done" })}
      >
        {done ? "Reopen" : "Mark done"}
      </button>
    </li>
  );
}

function AddTask() {
  const [title, setTitle] = useState("");
  const [missing, setMissing] = useState(false);
  const create = useCreateTask();
  const refresh = useRefreshAll();
  return (
    <form
      className="mb-6 flex flex-wrap items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (!title.trim()) return setMissing(true);
        setMissing(false);
        create.mutate({ title: title.trim(), assignee: "kushaan" }, { onSuccess: () => setTitle("") });
      }}
    >
      <div className="min-w-48 flex-1">
        <Field label="Task title" error={missing ? "A title is required." : undefined}>
          <input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
      </div>
      <button type="submit" className={btnCls} disabled={create.isPending}>
        Add task
      </button>
      <ErrorNote error={create.error} onReload={() => void refresh()} />
    </form>
  );
}

function Column({ title, tasks, empty }: { title: string; tasks: Task[]; empty: string }) {
  return (
    <div>
      <h2 className="mb-2 text-sm font-semibold">
        {title} ({tasks.length})
      </h2>
      {tasks.length === 0 ? (
        <Empty>{empty}</Empty>
      ) : (
        <ul className="space-y-2">
          {tasks.map((t) => (
            <Row key={t.id} task={t} />
          ))}
        </ul>
      )}
    </div>
  );
}

export default function Tasks() {
  const tasks = useTasks();
  const open = tasks.data?.filter((t) => t.status === "open") ?? [];
  const done = tasks.data?.filter((t) => t.status === "done") ?? [];
  return (
    <section>
      <PageHeader title="Tasks" />
      <AddTask />
      {tasks.isPending && <Loading />}
      {tasks.isError && <ErrorNote error={tasks.error} onReload={() => tasks.refetch()} />}
      {tasks.data && (
        <div className="grid gap-6 lg:grid-cols-2">
          <Column title="Open" tasks={open} empty="Nothing open." />
          <Column title="Done" tasks={done} empty="Nothing done yet." />
        </div>
      )}
    </section>
  );
}
