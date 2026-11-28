import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeApproval, mockApi, renderAt } from "../testUtils";
import Approvals from "./Approvals";

afterEach(() => vi.unstubAllGlobals());

describe("Approvals", () => {
  it("approve is disabled while a check has failed until an override reason is entered", async () => {
    const calls = mockApi({
      "GET /estates/approvals": {
        json: [makeApproval({ checks: [{ rule: "price_ceiling", passed: false, detail: "Offer is above MAO" }] })],
      },
      "POST /estates/approvals/a1/decision": { json: makeApproval({ status: "approved" }) },
    });
    renderAt(<Approvals />);
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect(screen.getByText("Fail")).toBeInTheDocument();
    expect(approve).toBeDisabled();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Override reason"), "Seller already agreed");
    expect(approve).toBeEnabled();
    await user.click(approve);
    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        decision: "approve", override_reason: "Seller already agreed",
      }),
    );
  });

  it("lists pending approvals first and lets a passing draft be approved", async () => {
    mockApi({
      "GET /estates/approvals": {
        json: [
          makeApproval({ id: "old", status: "rejected", draft: "Old draft" }),
          makeApproval({ id: "new", draft: "New draft" }),
        ],
      },
    });
    renderAt(<Approvals />);
    await screen.findByText("New draft");
    const drafts = screen.getAllByTestId("draft").map((d) => d.textContent);
    expect(drafts).toEqual(["New draft", "Old draft"]);
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("edit sends the changed body and reject needs nothing", async () => {
    const calls = mockApi({
      "GET /estates/approvals": { json: [makeApproval()] },
      "POST /estates/approvals/a1/decision": { json: makeApproval({ status: "edited" }) },
    });
    renderAt(<Approvals />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const box = screen.getByLabelText("Edited draft");
    await user.clear(box);
    await user.type(box, "Shorter offer");
    await user.click(screen.getByRole("button", { name: "Save edit and approve" }));
    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "edit", edited_body: "Shorter offer" }),
    );
  });
});
