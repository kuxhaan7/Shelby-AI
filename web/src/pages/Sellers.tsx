import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AddressInput from "../components/AddressInput";
import ErrorNote from "../components/ErrorNote";
import { btnCls, Empty, Field, ghostBtnCls, inputCls, Loading, PageHeader } from "../components/ui";
import { useCreateSeller, useLogContact, useOptOut, useRefreshAll, useSellers, useSellerToDeal } from "../hooks";
import type { ContactOutcome, Seller } from "../types";

const OUTCOMES: { value: ContactOutcome; label: string }[] = [
  { value: "reached", label: "Reached them" },
  { value: "no_answer", label: "No answer" },
  { value: "voicemail", label: "Left voicemail" },
  { value: "call_back", label: "Call back later" },
  { value: "not_interested", label: "Not interested" },
  { value: "wrong_number", label: "Wrong number" },
  { value: "do_not_call", label: "Asked not to be called (opts out)" },
];

/** +19735550142 -> (973) 555-0142. Anything else is shown as stored. */
export function formatPhone(e164: string): string {
  const m = /^\+1(\d{3})(\d{3})(\d{4})$/.exec(e164);
  return m ? `(${m[1]}) ${m[2]}-${m[3]}` : e164;
}

function formatDate(iso: string | null): string {
  if (!iso) return "Never";
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function todayLocal(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function LogCall({ seller, onDone }: { seller: Seller; onDone: () => void }) {
  const [outcome, setOutcome] = useState<ContactOutcome>("reached");
  const [note, setNote] = useState("");
  const log = useLogContact();
  const refresh = useRefreshAll();
  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2 rounded-xl border border-line bg-bg p-2"
      onSubmit={(e) => {
        e.preventDefault();
        log.mutate({ id: seller.id, expected_version: seller.version, outcome, note: note.trim() }, { onSuccess: onDone });
      }}
    >
      <div className="min-w-44">
        <Field label="How did the call go?">
          <select className={inputCls} value={outcome} onChange={(e) => setOutcome(e.target.value as ContactOutcome)}>
            {OUTCOMES.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <div className="min-w-44 flex-1">
        <Field label="Note">
          <input className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
      <button type="submit" className={btnCls} disabled={log.isPending}>
        Save call
      </button>
      <button type="button" className={ghostBtnCls} onClick={onDone}>
        Skip
      </button>
      <ErrorNote error={log.error} onReload={() => void refresh()} />
    </form>
  );
}

function Row({ seller }: { seller: Seller }) {
  const [logging, setLogging] = useState(false);
  const [confirmOptOut, setConfirmOptOut] = useState(false);
  const optOut = useOptOut();
  const toDeal = useSellerToDeal();
  const refresh = useRefreshAll();
  const navigate = useNavigate();
  const optedOut = seller.opted_out_at !== null;
  const label = seller.name ? `${seller.name}, ${seller.address}` : seller.address;
  const version = { id: seller.id, expected_version: seller.version };

  return (
    <tr className="border-t border-line align-top">
      <td className="px-3 py-3">
        <div className="font-medium">{seller.address}</div>
        {seller.name && <div className="text-xs text-muted">{seller.name}</div>}
        {logging && <LogCall seller={seller} onDone={() => setLogging(false)} />}
        <ErrorNote error={optOut.error ?? toDeal.error} onReload={() => void refresh()} />
      </td>
      <td className="px-3 py-3 whitespace-nowrap">{formatPhone(seller.phone)}</td>
      <td className="px-3 py-3 whitespace-nowrap">{formatDate(seller.last_contact_at)}</td>
      <td className="px-3 py-3">
        {optedOut ? (
          <span className="rounded-full bg-line px-2.5 py-1 text-xs font-medium text-muted">Opted out</span>
        ) : (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={ghostBtnCls}
              disabled
              title="Needs the calling setup (Twilio and the AI voice)"
              aria-label={`Shelby calls: ${label}`}
            >
              Shelby calls
            </button>
            <a
              className={btnCls}
              href={`tel:${seller.phone}`}
              aria-label={`I'll call: ${label}`}
              onClick={() => setLogging(true)}
            >
              I'll call
            </a>
          </div>
        )}
      </td>
      <td className="px-3 py-3">
        <div className="flex flex-wrap gap-2">
          {seller.deal_id ? (
            <Link className={ghostBtnCls} to={`/deals/${seller.deal_id}`}>
              Open deal
            </Link>
          ) : (
            <button
              type="button"
              className={ghostBtnCls}
              disabled={toDeal.isPending}
              aria-label={`Add to pipeline: ${label}`}
              onClick={() => toDeal.mutate(version, { onSuccess: (r) => navigate(`/deals/${r.deal.id}`) })}
            >
              Add to pipeline
            </button>
          )}
          {!optedOut &&
            (confirmOptOut ? (
              <button
                type="button"
                className={ghostBtnCls}
                disabled={optOut.isPending}
                aria-label={`Confirm opt out: ${label}`}
                onClick={() => optOut.mutate(version, { onSettled: () => setConfirmOptOut(false) })}
              >
                Confirm opt out
              </button>
            ) : (
              <button
                type="button"
                className={ghostBtnCls}
                aria-label={`Opt out: ${label}`}
                onClick={() => setConfirmOptOut(true)}
              >
                Opt out
              </button>
            ))}
        </div>
      </td>
    </tr>
  );
}

function AddSeller({ onDone }: { onDone: () => void }) {
  const [address, setAddress] = useState("");
  const [phone, setPhone] = useState("");
  const [name, setName] = useState("");
  const [consentDate, setConsentDate] = useState(todayLocal());
  const [source, setSource] = useState("");
  const [aiOk, setAiOk] = useState(true);
  const [tried, setTried] = useState(false);
  const create = useCreateSeller();
  const refresh = useRefreshAll();
  const missing = { address: !address.trim(), phone: !phone.trim(), source: !source.trim(), date: !consentDate };

  return (
    <form
      className="bg-surface mb-4 grid gap-3 rounded-2xl border border-line p-4 md:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (Object.values(missing).some(Boolean)) return;
        create.mutate(
          {
            address: address.trim(),
            phone: phone.trim(),
            name: name.trim(),
            consent_given_at: consentDate,
            consent_source: source.trim(),
            ai_calls_ok: aiOk,
          },
          { onSuccess: onDone },
        );
      }}
    >
      <Field label="Property address" error={tried && missing.address ? "Address is required." : undefined}>
        <AddressInput value={address} onChange={setAddress} />
      </Field>
      <Field label="Seller phone" error={tried && missing.phone ? "Phone is required." : undefined}>
        <input className={inputCls} type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
      </Field>
      <Field label="Seller name (optional)">
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Consent date" error={tried && missing.date ? "Consent date is required." : undefined}>
        <input className={inputCls} type="date" max={todayLocal()} value={consentDate} onChange={(e) => setConsentDate(e.target.value)} />
      </Field>
      <Field
        label="How they consented"
        error={tried && missing.source ? "Say where the consent came from." : undefined}
      >
        <input
          className={inputCls}
          placeholder="e.g. verbal on the first call, signed web form"
          value={source}
          onChange={(e) => setSource(e.target.value)}
        />
      </Field>
      <label className="flex items-center gap-2 self-end pb-2 text-sm">
        <input type="checkbox" checked={aiOk} onChange={(e) => setAiOk(e.target.checked)} />
        Agreed to calls from Shelby's AI voice
      </label>
      <div className="flex flex-wrap items-center gap-2 md:col-span-2">
        <button type="submit" className={btnCls} disabled={create.isPending}>
          Add seller
        </button>
        <button type="button" className={ghostBtnCls} onClick={onDone}>
          Cancel
        </button>
        <ErrorNote error={create.error} onReload={() => void refresh()} />
      </div>
    </form>
  );
}

export default function Sellers() {
  const sellers = useSellers();
  const [adding, setAdding] = useState(false);
  return (
    <section>
      <PageHeader title="Sellers">
        {!adding && (
          <button type="button" className={btnCls} onClick={() => setAdding(true)}>
            + Add seller
          </button>
        )}
      </PageHeader>
      <p className="mb-4 text-sm text-muted">
        Sellers who agreed to be in KushEstates. Only add someone after they have given consent.
      </p>
      {adding && <AddSeller onDone={() => setAdding(false)} />}
      {sellers.isPending && <Loading />}
      {sellers.isError && <ErrorNote error={sellers.error} onReload={() => sellers.refetch()} />}
      {sellers.data?.length === 0 && <Empty>No sellers yet. Add one once they have agreed to be contacted.</Empty>}
      {!!sellers.data?.length && (
        <div className="bg-surface overflow-x-auto rounded-2xl border border-line">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted">
              <tr>
                <th className="px-3 py-2 font-medium">Property address</th>
                <th className="px-3 py-2 font-medium">Seller number</th>
                <th className="px-3 py-2 font-medium">Last contact</th>
                <th className="px-3 py-2 font-medium">Reach out</th>
                <th className="px-3 py-2 font-medium">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {sellers.data.map((s) => (
                <Row key={s.id} seller={s} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
