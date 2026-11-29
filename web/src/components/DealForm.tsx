import { useState } from "react";
import { usePatchDeal } from "../hooks";
import { buildPatch, fromDeal, MONEY_FIELDS, type Errors, type FormState } from "../lib/dealForm";
import type { Deal } from "../types";
import AddressInput from "./AddressInput";
import CompsEditor from "./CompsEditor";
import ErrorNote from "./ErrorNote";
import { btnCls, Field, inputCls } from "./ui";

export default function DealForm({
  deal,
  onReload,
  saved,
  onSaved,
  onDirty,
}: {
  deal: Deal;
  onReload: () => void;
  saved: boolean;
  onSaved: () => void;
  onDirty: () => void;
}) {
  const [form, setForm] = useState<FormState>(() => fromDeal(deal));
  const [errors, setErrors] = useState<Errors>({});
  const patch = usePatchDeal(deal.id);

  const text = (key: keyof FormState & string, label: string) => (
    <Field label={label} error={errors[key]}>
      <input
        className={inputCls}
        value={form[key] as string}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
      />
    </Field>
  );

  return (
    <form
      className="bg-surface space-y-6 rounded-2xl border border-line p-5"
      noValidate
      onChange={onDirty}
      onSubmit={(e) => {
        e.preventDefault();
        onDirty();
        const built = buildPatch(form, deal.version);
        setErrors(built.ok ? {} : built.errors);
        // The form remounts when the saved version arrives, which drops per-call callbacks, so the
        // confirmation lives in the parent and is reported from the promise instead.
        if (built.ok) patch.mutateAsync(built.body).then(onSaved, () => undefined);
      }}
    >
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Address" error={errors.address}>
          <AddressInput value={form.address} onChange={(v) => setForm({ ...form, address: v })} />
        </Field>
        {text("state", "State")}
        {text("seller_name", "Seller name")}
        {text("seller_phone", "Seller phone")}
        {text("motivation", "Motivation")}
        <Field label="Exit type">
          <select
            className={inputCls}
            value={form.exit_type}
            onChange={(e) => setForm({ ...form, exit_type: e.target.value as FormState["exit_type"] })}
          >
            <option value="assignment">Assignment</option>
            <option value="double_close">Double close</option>
          </select>
        </Field>
      </div>

      <div>
        <h3 className="mb-2 text-sm font-semibold">Numbers</h3>
        <div className="grid gap-3 md:grid-cols-3">
          {MONEY_FIELDS.map(([key, label]) => (
            <div key={key}>{text(key, label)}</div>
          ))}
          <Field label="Repair level">
            <select
              className={inputCls}
              value={form.repair_level}
              onChange={(e) => setForm({ ...form, repair_level: e.target.value as FormState["repair_level"] })}
            >
              <option value="">Not set</option>
              <option value="light">Light</option>
              <option value="medium">Medium</option>
              <option value="heavy">Heavy</option>
            </select>
          </Field>
          <Field label="Buyer type">
            <select
              className={inputCls}
              value={form.buyer_type}
              onChange={(e) => setForm({ ...form, buyer_type: e.target.value as FormState["buyer_type"] })}
            >
              <option value="flip">Flip</option>
              <option value="rental">Rental</option>
            </select>
          </Field>
        </div>
      </div>

      <CompsEditor rows={form.comps} errors={errors} onChange={(comps) => setForm({ ...form, comps })} />

      <Field label="Notes">
        <textarea className={inputCls} rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
      </Field>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" className={btnCls} disabled={patch.isPending}>
          Save deal
        </button>
        {saved && <span className="text-sm text-ok">Saved.</span>}
        <ErrorNote error={patch.error} onReload={onReload} />
      </div>
    </form>
  );
}
