import type { ReactNode } from "react";

export const inputCls = "w-full rounded border border-line bg-bg px-2 py-1.5 text-sm text-fg";
export const btnCls =
  "rounded bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:cursor-not-allowed disabled:opacity-40";
export const ghostBtnCls = "rounded border border-line px-3 py-1.5 text-sm text-fg hover:bg-line disabled:opacity-40";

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
      <h1 className="text-2xl font-semibold">{title}</h1>
      {children}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded border border-dashed border-line p-4 text-sm text-muted">{children}</p>;
}

export function Loading() {
  return <p className="text-sm text-muted">Loading...</p>;
}
