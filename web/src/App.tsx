import { useQuery } from "@tanstack/react-query";
import { Route, Routes } from "react-router-dom";
import { api } from "./api";
import Shell from "./layout/Shell";
import Placeholder from "./pages/Placeholder";

interface Me {
  role: "anonymous" | "viewer" | "owner";
  email: string | null;
}

// Real screens for the first five arrive in Task 12; for now each is a titled placeholder.
const SCREENS: { path: string; title: string; phase?: number }[] = [
  { path: "deals", title: "Deals" },
  { path: "tasks", title: "Tasks" },
  { path: "approvals", title: "Approvals" },
  { path: "agents", title: "Agents" },
  { path: "knowledge", title: "Knowledge", phase: 3 },
  { path: "automations", title: "Automations", phase: 2 },
  { path: "usage", title: "Usage & Models", phase: 2 },
  { path: "memory", title: "Memory", phase: 2 },
  { path: "settings", title: "Settings", phase: 2 },
];

export default function App() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me") });

  if (me.isPending) return <p className="p-8 text-slate-500">Loading...</p>;
  if (me.isError) return <p className="p-8 text-red-700">Could not reach the server.</p>;

  if (me.data.role === "anonymous") {
    return (
      <div className="p-8">
        <a className="rounded bg-slate-900 px-4 py-2 text-white" href="/auth/login">
          Sign in
        </a>
      </div>
    );
  }
  if (me.data.role === "viewer") {
    return <p className="p-8">Not allowed: the dashboard is owner-only.</p>;
  }

  return (
    <Routes>
      <Route element={<Shell email={me.data.email} />}>
        <Route index element={<Placeholder title="Overview" />} />
        {SCREENS.map((s) => (
          <Route key={s.path} path={s.path} element={<Placeholder title={s.title} phase={s.phase} />} />
        ))}
        <Route path="*" element={<Placeholder title="Not found" />} />
      </Route>
    </Routes>
  );
}
