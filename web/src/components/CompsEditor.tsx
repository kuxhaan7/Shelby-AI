import AddressInput from "./AddressInput";
import { BLANK_COMP, type CompRow, type Errors } from "../lib/dealForm";
import { Field, ghostBtnCls, inputCls } from "./ui";

const COLUMNS = [
  ["address", "Address", "text"],
  ["sold_price", "Sold price", "text"],
  ["sqft", "Sqft", "text"],
  ["distance_mi", "Distance (mi)", "text"],
  ["sold_date", "Sold date", "date"],
] as const;

export default function CompsEditor({
  rows,
  errors,
  onChange,
}: {
  rows: CompRow[];
  errors: Errors;
  onChange: (rows: CompRow[]) => void;
}) {
  const set = (i: number, key: keyof CompRow, value: string) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, [key]: value } : r)));
  return (
    <fieldset className="space-y-3">
      <legend className="mb-1 text-sm font-semibold">Comps</legend>
      {rows.length === 0 && <p className="text-sm text-muted">No comps yet. Analysis needs at least three.</p>}
      {rows.map((row, i) => (
        <div key={i} className="grid grid-cols-2 gap-2 rounded-xl border border-line bg-bg p-2 md:grid-cols-6">
          {COLUMNS.map(([key, label, type]) => (
            <div key={key} className={key === "address" ? "col-span-2" : ""}>
              <Field label={`Comp ${i + 1} ${label}`} error={errors[`comps.${i}.${key}`]}>
                {key === "address" ? (
                  <AddressInput value={row[key]} onChange={(v) => set(i, key, v)} />
                ) : (
                  <input
                    className={inputCls}
                    type={type}
                    value={row[key]}
                    onChange={(e) => set(i, key, e.target.value)}
                  />
                )}
              </Field>
            </div>
          ))}
          <button
            type="button"
            className={`${ghostBtnCls} self-end`}
            aria-label={`Remove comp ${i + 1}`}
            onClick={() => onChange(rows.filter((_, j) => j !== i))}
          >
            Remove
          </button>
        </div>
      ))}
      <button type="button" className={ghostBtnCls} onClick={() => onChange([...rows, { ...BLANK_COMP }])}>
        Add comp
      </button>
    </fieldset>
  );
}
