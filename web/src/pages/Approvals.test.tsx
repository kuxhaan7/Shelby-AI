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

  it("edit sends the changed body", async () => {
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

  it("reject sends only the decision", async () => {
    const calls = mockApi({
      "GET /estates/approvals": { json: [makeApproval({ checks: [{ rule: "price_ceiling", passed: false, detail: "" }] })] },
      "POST /estates/approvals/a1/decision": { json: makeApproval({ status: "rejected" }) },
    });
    renderAt(<Approvals />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Override reason"), "typed but irrelevant");
    await user.click(screen.getByRole("button", { name: "Reject" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "reject" }));
  });

  it("an already-decided 409 refetches the approvals list", async () => {
    let gets = 0;
    mockApi({
      "GET /estates/approvals": () => {
        gets += 1;
        return { json: gets === 1 ? [makeApproval()] : [makeApproval({ status: "approved" })] };
      },
      "POST /estates/approvals/a1/decision": { status: 409, json: { detail: "approval a1 is already approved" } },
    });
    renderAt(<Approvals />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText("approval a1 is already approved")).toBeInTheDocument();
    await vi.waitFor(() => expect(gets).toBeGreaterThan(1));
    await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument());
  });

  it("visiting /approvals/<id> highlights that approval", async () => {
    mockApi({
      "GET /estates/approvals": { json: [makeApproval({ id: "other", draft: "Other" }), makeApproval({ id: "target", draft: "Target" })] },
    });
    renderAt(<Approvals />, "/approvals/target", "/approvals/:approvalId");
    const card = (await screen.findByText("Target")).closest("article")!;
    expect(card).toHaveAttribute("aria-current", "true");
    expect(screen.getByText("Other").closest("article")).not.toHaveAttribute("aria-current");
  });

  it("an unknown or decided id shows the list with a note", async () => {
    mockApi({ "GET /estates/approvals": { json: [makeApproval({ id: "a1" })] } });
    renderAt(<Approvals />, "/approvals/nope", "/approvals/:approvalId");
    expect(await screen.findByText(/no longer pending|not found/i)).toBeInTheDocument();
    expect(screen.getByText("Dear Pat, we offer $200,000.")).toBeInTheDocument();
  });
});
