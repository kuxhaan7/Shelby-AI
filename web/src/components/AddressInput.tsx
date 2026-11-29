import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { inputCls } from "./ui";

const MIN_CHARS = 3;
const DELAY_MS = 250;

/**
 * A text input that offers matching street addresses (Google, through the server) as the owner
 * types. Suggestions are a convenience only: if the lookup fails or is off, it stays a plain input.
 */
export default function AddressInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [options, setOptions] = useState<string[]>([]);
  const [active, setActive] = useState(-1);
  const typed = useRef(false); // suggestions follow typing, never the value loaded from the server
  const latest = useRef(0);

  useEffect(() => {
    if (!typed.current) return;
    const text = value.trim();
    if (text.length < MIN_CHARS) {
      setOptions([]);
      return;
    }
    const mine = ++latest.current;
    const timer = setTimeout(() => {
      api<{ suggestions: string[] }>(`/estates/places/suggest?q=${encodeURIComponent(text)}`)
        .then((r) => mine === latest.current && setOptions(r.suggestions.filter((s) => s !== value)))
        .catch(() => mine === latest.current && setOptions([]));
    }, DELAY_MS);
    return () => clearTimeout(timer);
  }, [value]);

  const pick = (address: string) => {
    typed.current = false;
    latest.current++;
    setOptions([]);
    setActive(-1);
    onChange(address);
  };

  return (
    <div className="relative">
      <input
        className={inputCls}
        value={value}
        autoComplete="off"
        role="combobox"
        aria-expanded={options.length > 0}
        aria-autocomplete="list"
        onChange={(e) => {
          typed.current = true;
          setActive(-1);
          onChange(e.target.value);
        }}
        onBlur={() => setOptions([])}
        onKeyDown={(e) => {
          if (options.length === 0) return;
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const step = e.key === "ArrowDown" ? 1 : -1;
            setActive((active + step + options.length) % options.length);
          } else if (e.key === "Enter" && active >= 0) {
            e.preventDefault();
            pick(options[active]);
          } else if (e.key === "Escape") {
            setOptions([]);
          }
        }}
      />
      {options.length > 0 && (
        <ul role="listbox" className="absolute z-10 mt-1 w-full rounded-2xl border border-line bg-surface shadow">
          {options.map((o, i) => (
            <li
              key={o}
              role="option"
              aria-selected={i === active}
              className={`cursor-pointer px-2 py-1.5 text-sm hover:bg-line ${i === active ? "bg-line" : ""}`}
              // mousedown, not click: the input's blur would close the list before a click lands
              onMouseDown={(e) => {
                e.preventDefault();
                pick(o);
              }}
            >
              {o}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
