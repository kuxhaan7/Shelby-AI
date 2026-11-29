import { useState } from "react";
import { useAsk } from "../hooks";
import ErrorNote from "./ErrorNote";
import { btnCls, inputCls } from "./ui";

/** A drawer on every page: one message to /chat, the reply underneath. */
export default function AskShelby() {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const ask = useAsk();

  return (
    <>
      <button
        type="button"
        className={`${btnCls} fixed right-4 bottom-4 shadow-lg`}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        Ask Shelby
      </button>
      {open && (
        <aside
          role="dialog"
          aria-label="Ask Shelby"
          className="fixed right-0 bottom-16 z-10 flex max-h-[70vh] w-full flex-col gap-3 overflow-y-auto border border-line bg-surface p-4 shadow-xl sm:right-4 sm:w-96 sm:rounded-2xl"
        >
          <form
            className="flex flex-col gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (text.trim()) ask.mutate(text.trim());
            }}
          >
            <label className="text-xs text-muted" htmlFor="ask-message">
              Message
            </label>
            <textarea id="ask-message" className={inputCls} rows={3} value={text} onChange={(e) => setText(e.target.value)} />
            <button type="submit" className={btnCls} disabled={ask.isPending || !text.trim()}>
              Send
            </button>
          </form>
          {ask.isPending && <p className="text-sm text-muted">Thinking...</p>}
          <ErrorNote error={ask.error} />
          {ask.data && <p className="text-sm whitespace-pre-wrap">{ask.data.reply}</p>}
        </aside>
      )}
    </>
  );
}
