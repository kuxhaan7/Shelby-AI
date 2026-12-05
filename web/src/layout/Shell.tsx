import { NavLink, Outlet } from "react-router-dom";
import AskShelby from "../components/AskShelby";

export const NAV = [
  { to: "/sellers", label: "Sellers" },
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
    <div className="flex min-h-screen flex-col gap-4 p-3 text-fg md:flex-row md:p-5">
      <aside className="bg-surface shrink-0 rounded-2xl border border-line p-3 md:sticky md:top-5 md:h-[calc(100vh-2.5rem)] md:w-60 md:p-4">
        <div className="mb-3 flex items-center gap-2.5 md:mb-5">
          <span
            aria-hidden="true"
            className="bg-accent flex h-9 w-9 items-center justify-center rounded-xl text-base font-bold text-accent-fg"
          >
            K
          </span>
          <span className="text-lg font-bold tracking-tight">KushEstates</span>
        </div>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto md:flex-col">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                `rounded-xl px-3.5 py-2 text-sm font-medium whitespace-nowrap transition ${
                  isActive ? "bg-accent text-accent-fg" : "text-fg hover:bg-white/70"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <a
          href="/"
          className="mt-3 block rounded-xl px-3.5 py-2 text-sm font-medium whitespace-nowrap text-fg transition hover:bg-white/70 md:mt-6"
        >
          &larr; Back to Shelby
        </a>
        {email && <div className="mt-4 hidden truncate text-xs text-muted md:block">{email}</div>}
      </aside>
      <main className="min-w-0 flex-1 px-1 py-2 md:px-4 md:py-3">
        <Outlet />
      </main>
      <AskShelby />
    </div>
  );
}
