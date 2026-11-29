import { useState } from "react";
import AddressInput from "./AddressInput";
import { useCreateDeal, useRefreshAll } from "../hooks";
import ErrorNote from "./ErrorNote";
import { btnCls, Field, ghostBtnCls } from "./ui";

export default function NewDealForm({ onDone }: { onDone: () => void }) {
  const [address, setAddress] = useState("");
  const [missing, setMissing] = useState(false);
  const create = useCreateDeal();
  const refresh = useRefreshAll();
  return (
    <form
      className="mb-4 flex flex-wrap items-end gap-2 rounded-2xl border border-line bg-surface p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!address.trim()) return setMissing(true);
        setMissing(false);
        create.mutate({ address: address.trim() }, { onSuccess: onDone });
      }}
    >
      <div className="min-w-56 flex-1">
        <Field label="Address" error={missing ? "Address is required." : undefined}>
          <AddressInput value={address} onChange={setAddress} />
        </Field>
      </div>
      <button type="submit" className={btnCls} disabled={create.isPending}>
        Create deal
      </button>
      <button type="button" className={ghostBtnCls} onClick={onDone}>
        Cancel
      </button>
      <ErrorNote error={create.error} onReload={() => void refresh()} />
    </form>
  );
}
