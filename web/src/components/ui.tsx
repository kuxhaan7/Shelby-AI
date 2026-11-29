import type { ReactNode } from "react";

export const inputCls = "w-full rounded-lg border border-line bg-bg px-3 py-2 text-sm text-fg placeholder:text-muted";
export const btnCls =
  "rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-fg transition disabled:cursor-not-allowed disabled:opacity-40";
export const ghostBtnCls = "rounded-lg border border-line bg-bg px-4 py-2 text-sm font-medium text-fg transition hover:bg-white disabled:opacity-40";

export function Field({ label, error, children }: { label: string; error?: string; children: ReactNode }) {
  return (
    <div className="text-sm">
      <label className="block">
        <span className="mb-1 block text-xs text-muted">{label}</span>
        {children}
      </label>
      {error && (
        <span role="alert" className="mt-1 block text-xs text-danger">
          {error}
        </span>
      )}
    </div>
  );
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
      <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
      {children}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-2xl border border-dashed border-line p-4 text-sm text-muted">{children}</p>;
}

export function Loading() {
  return <p className="text-sm text-muted">Loading...</p>;
}
