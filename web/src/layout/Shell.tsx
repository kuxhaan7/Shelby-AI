import { NavLink, Outlet } from "react-router-dom";
import AskShelby from "../components/AskShelby";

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
    <div className="flex min-h-screen flex-col bg-bg text-fg md:flex-row">
      <aside className="shrink-0 border-b border-line bg-surface p-3 md:w-56 md:border-r md:border-b-0 md:p-4">
        <div className="mb-2 text-lg font-bold md:mb-4">KushEstates</div>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto md:flex-col">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                `rounded px-3 py-2 text-sm whitespace-nowrap ${isActive ? "bg-accent text-accent-fg" : "text-fg hover:bg-line"}`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        {email && <div className="mt-4 hidden truncate text-xs text-muted md:block">{email}</div>}
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-8">
        <Outlet />
      </main>
      <AskShelby />
    </div>
  );
}
