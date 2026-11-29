import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeApproval, makeDeal, mockApi, renderAt } from "../testUtils";
import DealDetail from "./DealDetail";

afterEach(() => vi.unstubAllGlobals());

const open = () => renderAt(<DealDetail />, "/deals/d1", "/deals/:id");

describe("Deal detail", () => {
  it("money fields reject currency-formatted text and send plain numbers", async () => {
    const calls = mockApi({
      "GET /estates/deals/d1": { json: makeDeal() },
      "PATCH /estates/deals/d1": { json: makeDeal({ version: 2 }) },
    });
    open();
    const user = userEvent.setup();
    const arv = await screen.findByLabelText("ARV");
    await user.type(arv, "$320,000");
    await user.click(screen.getByRole("button", { name: "Save deal" }));
    expect(screen.getByText(/plain number/i)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);

    await user.clear(arv);
    await user.type(arv, "320000");
    await user.click(screen.getByRole("button", { name: "Save deal" }));
    await vi.waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    const body = calls.find((c) => c.method === "PATCH")!.body as { expected_version: number; numbers: { arv: number } };
    expect(body.expected_version).toBe(1);
    expect(body.numbers.arv).toBe(320000);
    expect(typeof body.numbers.arv).toBe("number");
  });

  it("shows Saved. after a successful save even though the form remounts on the new version", async () => {
    let version = 1;
    mockApi({
      "GET /estates/deals/d1": () => ({ json: makeDeal({ version }) }),
      "PATCH /estates/deals/d1": () => {
        version = 2;
        return { json: makeDeal({ version: 2 }) };
      },
    });
    open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Save deal" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Seller name"), "x");
    expect(screen.queryByText("Saved.")).not.toBeInTheDocument();
  });

  it("a 409 version conflict shows the reload message", async () => {
    let gets = 0;
    mockApi({
      "GET /estates/deals/d1": () => {
        gets += 1;
        return { json: makeDeal({ version: gets }) };
      },
      "PATCH /estates/deals/d1": { status: 409, json: { detail: "version conflict", current_version: 5 } },
    });
    open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Save deal" }));
    expect(await screen.findByText("This changed elsewhere. Reload to continue.")).toBeInTheDocument();
    const before = gets;
    await user.click(screen.getByRole("button", { name: "Reload" }));
    await vi.waitFor(() => expect(gets).toBeGreaterThan(before));
  });

  it("run analysis renders the table returned by the API", async () => {
    mockApi({
      "GET /estates/deals/d1": { json: makeDeal({ stage: "analysis" }) },
      "POST /estates/deals/d1/analysis": { json: { mao: 150000, render: "| Item | Value |\n| MAO | $150,000 |" } },
    });
    open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Run analysis" }));
    expect(await screen.findByText(/MAO \| \$150,000/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Draft call script" })).not.toBeInTheDocument();
  });

  it("an agent failure (502) shows the error and no approval link", async () => {
    mockApi({
      "GET /estates/deals/d1": { json: makeDeal({ stage: "offer" }) },
      "POST /estates/deals/d1/run": { status: 502, json: { detail: "The agent failed. Try again." } },
    });
    open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Draft offer" }));
    expect(await screen.findByText("The agent failed. Try again.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /approval/i })).not.toBeInTheDocument();
  });

  it("a successful run links to the new approval and sends call notes for a summary", async () => {
    const calls = mockApi({
      "GET /estates/deals/d1": { json: makeDeal() },
      "POST /estates/deals/d1/run": { json: makeApproval({ kind: "call_summary" }) },
    });
    open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Summarize call" }));
    await user.type(screen.getByLabelText("Call notes"), "Seller wants 200k");
    await user.click(screen.getByRole("button", { name: "Send notes" }));
    expect(await screen.findByRole("link", { name: /review approval/i })).toHaveAttribute("href", "/approvals/a1");
    expect(calls.find((c) => c.method === "POST" && c.path.endsWith("/run"))?.body).toEqual({
      kind: "call_summary",
      instructions: "Seller wants 200k",
    });
  });

  it("manual move needs a reason", async () => {
    const calls = mockApi({
      "GET /estates/deals/d1": { json: makeDeal() },
      "POST /estates/deals/d1/move": { json: makeDeal({ stage: "contract", version: 2 }) },
    });
    open();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Move to stage"), "contract");
    await user.click(screen.getByRole("button", { name: "Move stage" }));
    expect(screen.getByText("A reason is required.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.type(screen.getByLabelText("Reason"), "Signed on site");
    await user.click(screen.getByRole("button", { name: "Move stage" }));
    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        stage: "contract", reason: "Signed on site", expected_version: 1,
      }),
    );
  });
});

describe("Address and comps check", () => {
  it("shows what Google read and lists only the failed checks", async () => {
    mockApi({
      "GET /estates/deals/d1": { json: makeDeal() },
      "POST /estates/deals/d1/validate": {
        json: {
          address: {
            input: "12 Oak St",
            place: { formatted: "12 Oak St, Paterson, NJ 07501, USA", lat: 1, lng: 2, precise: true, partial: false },
          },
          comps: [
            {
              address: "9 Elm St",
              place: null,
              distance_mi: null,
              checks: [{ rule: "comp_address_found", passed: false, detail: "Google could not find this address" }],
            },
          ],
          summary: [{ rule: "comp_count", passed: true, detail: "" }],
        },
      },
    });
    open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Check address and comps" }));
    expect(await screen.findByText("12 Oak St, Paterson, NJ 07501, USA")).toBeInTheDocument();
    expect(screen.getByText("Google could not find this address")).toBeInTheDocument();
  });
});
