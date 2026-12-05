import { useQuery } from "@tanstack/react-query";
import { Route, Routes } from "react-router-dom";
import { api } from "./api";
import Shell from "./layout/Shell";
import Agents from "./pages/Agents";
import Approvals from "./pages/Approvals";
import DealDetail from "./pages/DealDetail";
import Deals from "./pages/Deals";
import Overview from "./pages/Overview";
import Placeholder from "./pages/Placeholder";
import Sellers from "./pages/Sellers";
import Tasks from "./pages/Tasks";

interface Me {
  role: "anonymous" | "viewer" | "owner";
  email: string | null;
}

// Screens that arrive in later phases stay titled placeholders.
const PLACEHOLDERS: { path: string; title: string; phase: number }[] = [
  { path: "knowledge", title: "Knowledge", phase: 3 },
  { path: "automations", title: "Automations", phase: 2 },
  { path: "usage", title: "Usage & Models", phase: 2 },
  { path: "memory", title: "Memory", phase: 2 },
  { path: "settings", title: "Settings", phase: 2 },
];

export default function App() {
  // No retry: a down server should show the error at once, not "Loading..." for seconds.
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me"), retry: false });

  if (me.isPending) return <p className="p-8 text-muted">Loading...</p>;
  if (me.isError) return <p className="p-8 text-danger">Could not reach the server.</p>;

  if (me.data.role === "anonymous") {
    return (
      <div className="p-8">
        <a className="rounded bg-accent px-4 py-2 text-accent-fg" href="/auth/login">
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
        <Route index element={<Overview />} />
        <Route path="sellers" element={<Sellers />} />
        <Route path="deals" element={<Deals />} />
        <Route path="deals/:id" element={<DealDetail />} />
        <Route path="tasks" element={<Tasks />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="approvals/:approvalId" element={<Approvals />} />
        <Route path="agents" element={<Agents />} />
        {PLACEHOLDERS.map((s) => (
          <Route key={s.path} path={s.path} element={<Placeholder title={s.title} phase={s.phase} />} />
        ))}
        <Route path="*" element={<Placeholder title="Not found" />} />
      </Route>
    </Routes>
  );
}
