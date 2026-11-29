import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeDeal, makeTask, mockApi, renderAt } from "../testUtils";
import Deals from "./Deals";

afterEach(() => vi.unstubAllGlobals());

describe("Deals board", () => {
  it("board groups deals into stage columns in handbook order and shows Dead last", async () => {
    mockApi({
      "GET /estates/deals": {
        json: [
          makeDeal({ id: "d1", address: "1 Lead Ln", stage: "lead" }),
          makeDeal({ id: "d2", address: "2 Offer Rd", stage: "offer" }),
          makeDeal({ id: "d3", address: "3 Dead Ct", stage: "dead" }),
        ],
      },
      "GET /estates/tasks": { json: [] },
    });
    renderAt(<Deals />);
    await screen.findByText("1 Lead Ln");
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual([
      "Lead", "Analysis", "Offer", "Contract", "Open title", "Marketing",
      "Showings", "Assignment", "Title clearance", "Closing", "Post close", "Dead",
    ]);
    const offer = screen.getByRole("region", { name: "Offer" });
    expect(within(offer).getByText("2 Offer Rd")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Dead" })).getByText("3 Dead Ct")).toBeInTheDocument();
  });

  it("a card shows the next open task, its assignee and the fee chip", async () => {
    const deal = makeDeal({ numbers: { ...makeDeal().numbers, assignment_fee: 12000 } });
    mockApi({
      "GET /estates/deals": { json: [deal] },
      "GET /estates/tasks": {
        json: [
          makeTask({ id: "t1", title: "Later task", due: "2026-12-30" }),
          makeTask({ id: "t2", title: "Sooner task", due: "2026-12-01", assignee: "partner" }),
          makeTask({ id: "t3", title: "Finished task", status: "done", due: "2026-11-01" }),
        ],
      },
    });
    renderAt(<Deals />);
    const card = (await screen.findByText("12 Oak St")).closest("article")!;
    expect(await within(card).findByText("Next: Sooner task (partner)")).toBeInTheDocument();
    expect(within(card).queryByText(/Later task|Finished task/)).not.toBeInTheDocument();
    expect(within(card).getByText("$12,000 fee")).toBeInTheDocument();
  });

  it("new deal requires an address", async () => {
    const calls = mockApi({
      "GET /estates/deals": { json: [] },
      "GET /estates/tasks": { json: [] },
      "POST /estates/deals": { status: 201, json: makeDeal() },
    });
    renderAt(<Deals />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New deal" }));
    await user.click(screen.getByRole("button", { name: "Create deal" }));
    expect(screen.getByText("Address is required.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.type(screen.getByLabelText("Address"), "12 Oak St");
    await user.click(screen.getByRole("button", { name: "Create deal" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ address: "12 Oak St" }));
  });
});
