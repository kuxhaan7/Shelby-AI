import { useState } from "react";
import { useMoveDeal } from "../hooks";
import { stageLabel } from "../lib/money";
import { BOARD_STAGES, type Deal, type Stage } from "../types";
import ErrorNote from "./ErrorNote";
import { btnCls, Field, inputCls } from "./ui";

export default function MovePanel({ deal, onReload }: { deal: Deal; onReload: () => void }) {
  const others = BOARD_STAGES.filter((s) => s !== deal.stage);
  const [stage, setStage] = useState<Stage>(others[0]);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const move = useMoveDeal(deal.id);

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!reason.trim()) return setMissing(true);
        setMissing(false);
        move.mutate({ stage, reason: reason.trim(), expected_version: deal.version }, { onSuccess: () => setReason("") });
      }}
    >
      <h2 className="text-sm font-semibold">Move stage</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Move to stage">
          <select className={inputCls} value={stage} onChange={(e) => setStage(e.target.value as Stage)}>
            {others.map((s) => (
              <option key={s} value={s}>
                {stageLabel(s)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Reason" error={missing ? "A reason is required." : undefined}>
          <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
      </div>
      <button type="submit" className={btnCls} disabled={move.isPending}>
        Move stage
      </button>
      <ErrorNote error={move.error} onReload={onReload} />
    </form>
  );
}
