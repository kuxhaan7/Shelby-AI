import { NavLink, Outlet } from "react-router-dom";

export const NAV = [
  { to: "/", label: "Overview" },
  { to: "/deals", label: "Deals" },
  { to: "/tasks", label: "Tasks" },
  { to: "/approvals", label: "Approvals" },
  { to: "/agents", label: "Agents" },
  { to: "/knowledge", label: "Knowledge" },
  { to: "/automations", label: "Automations" },
  { to: "/usage", label: "Usage & Models" },
  { to: "/memory", label: "Memory" },
  { to: "/settings", label: "Settings" },
];

export default function Shell({ email }: { email: string | null }) {
  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <aside className="w-56 shrink-0 border-r border-slate-200 bg-white p-4">
        <div className="mb-4 text-lg font-bold">KushEstates</div>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                `rounded px-3 py-2 text-sm ${isActive ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"}`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        {email && <div className="mt-6 truncate text-xs text-slate-500">{email}</div>}
      </aside>
      <main className="flex-1 p-8">
        <Outlet />
      </main>
    </div>
  );
}
