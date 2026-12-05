import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeSeller, mockApi, renderAt } from "../testUtils";
import Sellers, { formatPhone } from "./Sellers";

afterEach(() => vi.unstubAllGlobals());

const LABEL = "Pat, 12 Oak St, Newark, NJ";

describe("Sellers", () => {
  it("lists address, number and last contact, with Shelby calls disabled and I'll call as a tel: link", async () => {
    mockApi({
      "GET /estates/sellers": {
        json: [makeSeller(), makeSeller({ id: "s2", name: "", address: "88 Pine Ave", last_contact_at: "2026-11-24T15:00:00Z" })],
      },
    });
    renderAt(<Sellers />);
    expect(await screen.findByText("12 Oak St, Newark, NJ")).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    expect(within(rows[1]).getByText("(973) 555-0142")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Never")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Nov 24, 2026")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Shelby calls: ${LABEL}` })).toBeDisabled();
    expect(screen.getByRole("link", { name: `I'll call: ${LABEL}` })).toHaveAttribute("href", "tel:+19735550142");
  });

  it("after I'll call, logs how the call went", async () => {
    const calls = mockApi({
      "GET /estates/sellers": { json: [makeSeller()] },
      "POST /estates/sellers/s1/contacts": { json: makeSeller({ version: 2 }) },
    });
    renderAt(<Sellers />);
    const user = userEvent.setup();
    const link = await screen.findByRole("link", { name: `I'll call: ${LABEL}` });
    link.addEventListener("click", (e) => e.preventDefault()); // jsdom cannot open a dialer
    await user.click(link);
    await user.selectOptions(screen.getByLabelText("How did the call go?"), "call_back");
    await user.type(screen.getByLabelText("Note"), "after 5pm");
    await user.click(screen.getByRole("button", { name: "Save call" }));
    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        expected_version: 1,
        outcome: "call_back",
        note: "after 5pm",
      }),
    );
  });

  it("an opted-out seller shows Opted out in place of both buttons", async () => {
    mockApi({ "GET /estates/sellers": { json: [makeSeller({ opted_out_at: "2026-11-25T10:00:00Z" })] } });
    renderAt(<Sellers />);
    expect(await screen.findByText("Opted out")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /I'll call/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Shelby calls/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Opt out/ })).not.toBeInTheDocument();
  });

  it("opting out asks for confirmation first", async () => {
    const calls = mockApi({
      "GET /estates/sellers": { json: [makeSeller()] },
      "POST /estates/sellers/s1/opt-out": { json: makeSeller({ version: 2, opted_out_at: "2026-11-30T10:00:00Z" }) },
    });
    renderAt(<Sellers />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: `Opt out: ${LABEL}` }));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.click(screen.getByRole("button", { name: `Confirm opt out: ${LABEL}` }));
    await vi.waitFor(() =>
      expect(calls.find((c) => c.path === "/estates/sellers/s1/opt-out")?.body).toEqual({ expected_version: 1 }),
    );
  });

  it("adds a seller with consent; the form refuses to send without a consent source", async () => {
    const calls = mockApi({
      "GET /estates/sellers": { json: [] },
      "POST /estates/sellers": { status: 201, json: makeSeller() },
    });
    renderAt(<Sellers />);
    const user = userEvent.setup();
    expect(await screen.findByText(/No sellers yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "+ Add seller" }));
    await user.type(screen.getByLabelText("Property address"), "12 Oak St");
    await user.type(screen.getByLabelText("Seller phone"), "973-555-0142");
    await user.click(screen.getByRole("button", { name: "Add seller" }));
    expect(screen.getByText("Say where the consent came from.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.type(screen.getByLabelText("How they consented"), "verbal on the first call");
    await user.click(screen.getByRole("button", { name: "Add seller" }));
    await vi.waitFor(() => {
      const body = calls.find((c) => c.method === "POST")?.body as Record<string, unknown>;
      expect(body).toMatchObject({
        address: "12 Oak St",
        phone: "973-555-0142",
        name: "",
        consent_source: "verbal on the first call",
        ai_calls_ok: true,
      });
      expect(body.consent_given_at).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    });
  });

  it("formats US numbers and leaves anything else alone", () => {
    expect(formatPhone("+16095550177")).toBe("(609) 555-0177");
    expect(formatPhone("+442079460958")).toBe("+442079460958");
  });
});
