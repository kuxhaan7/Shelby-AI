import { useValidateDeal } from "../hooks";
import type { ValidationCheck } from "../types";
import ErrorNote from "./ErrorNote";
import { ghostBtnCls } from "./ui";

function Problems({ checks }: { checks: ValidationCheck[] }) {
  const failed = checks.filter((c) => !c.passed);
  if (failed.length === 0) return <span className="text-sm">All checks pass.</span>;
  return (
    <ul className="list-disc space-y-0.5 pl-5 text-sm">
      {failed.map((c) => (
        <li key={c.rule}>{c.detail}</li>
      ))}
    </ul>
  );
}

/** Looks the address and comps up on Google and checks the comps against the Handbook. Advisory only. */
export default function ValidatePanel({ dealId }: { dealId: string }) {
  const validate = useValidateDeal(dealId);
  const r = validate.data;

  return (
    <section aria-label="Address and comps" className="space-y-3">
      <h2 className="text-sm font-semibold">Address and comps</h2>
      <button type="button" className={ghostBtnCls} disabled={validate.isPending} onClick={() => validate.mutate()}>
        {validate.isPending ? "Checking..." : "Check address and comps"}
      </button>
      {validate.isError && <ErrorNote error={validate.error} />}
      {r && (
        <div className="space-y-3">
          {r.address.place === null ? (
            <p className="text-sm">Google could not find this address: {r.address.input}</p>
          ) : (
            <p className="text-sm">
              Google reads it as <strong>{r.address.place.formatted}</strong>
              {r.address.place.partial && " (partial match: check the street, number and unit)"}
              {!r.address.place.precise && " (not an exact street address)"}
            </p>
          )}
          <Problems checks={r.summary} />
          {r.comps.map((c) => (
            <div key={c.address} className="rounded-xl border border-line bg-bg p-2">
              <div className="text-sm font-medium">
                {c.address}
                {c.distance_mi !== null && <span className="text-muted"> ({c.distance_mi.toFixed(2)} mi away)</span>}
              </div>
              <Problems checks={c.checks} />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
