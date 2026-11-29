import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi, renderAt } from "../testUtils";
import AddressInput from "./AddressInput";

afterEach(() => vi.unstubAllGlobals());

function Harness({ initial = "" }: { initial?: string }) {
  const [v, setV] = useState(initial);
  return (
    <label>
      Address
      <AddressInput value={v} onChange={setV} />
    </label>
  );
}

describe("Address suggestions", () => {
  it("offers addresses while typing and fills the box when one is picked", async () => {
    const calls = mockApi({
      "GET /estates/places/suggest": { json: { suggestions: ["12 Oak St, Paterson, NJ, USA"] } },
    });
    renderAt(<Harness />, "/", "/");
    const user = userEvent.setup();
    const box = screen.getByRole("combobox");
    await user.type(box, "12 Oak");
    await user.click(await screen.findByRole("option", { name: "12 Oak St, Paterson, NJ, USA" }));
    expect(box).toHaveValue("12 Oak St, Paterson, NJ, USA");
    expect(screen.queryByRole("option")).toBeNull();
    expect(calls.every((c) => c.path === "/estates/places/suggest")).toBe(true);
  });

  it("does not look anything up for a value that was loaded, not typed", async () => {
    const calls = mockApi({});
    renderAt(<Harness initial="12 Oak St" />, "/", "/");
    await new Promise((r) => setTimeout(r, 400));
    expect(calls.length).toBe(0);
  });

  it("stays a plain input when the lookup fails", async () => {
    mockApi({ "GET /estates/places/suggest": { status: 503, json: { detail: "off" } } });
    renderAt(<Harness />, "/", "/");
    const user = userEvent.setup();
    await user.type(screen.getByRole("combobox"), "12 Oak");
    await new Promise((r) => setTimeout(r, 400));
    expect(screen.queryByRole("option")).toBeNull();
    expect(screen.getByRole("combobox")).toHaveValue("12 Oak");
  });
});
