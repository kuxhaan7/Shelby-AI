import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi, renderAt } from "../testUtils";
import Overview from "./Overview";

afterEach(() => vi.unstubAllGlobals());

describe("Overview", () => {
  it("shows counts and a dash for averages that are null", async () => {
    mockApi({
      "GET /estates/overview": {
        json: {
          deals_by_stage: { lead: 2, analysis: 1, dead: 1 },
          pending_approvals: 3,
          open_tasks: 4,
          spend_today_usd: 1.5,
          review: { closed_deals: 0, avg_days_lead_to_contract: 12.34, avg_days_contract_to_closing: null },
        },
      },
    });
    renderAt(<Overview />);
    expect(await screen.findByLabelText("Pending approvals")).toHaveTextContent("3");
    expect(screen.getByLabelText("Open tasks")).toHaveTextContent("4");
    expect(screen.getByLabelText("Deals in pipeline")).toHaveTextContent("3");
    expect(screen.getByLabelText("Avg days lead to contract")).toHaveTextContent("12.3");
    expect(screen.getByLabelText("Avg days contract to closing")).toHaveTextContent("-");
    expect(screen.getByLabelText("Spend today")).toHaveTextContent("$1.50");
  });

  it("shows spend in cents", async () => {
    mockApi({
      "GET /estates/overview": {
        json: {
          deals_by_stage: {},
          pending_approvals: 0,
          open_tasks: 0,
          spend_today_usd: 0.034,
          review: { closed_deals: 0, avg_days_lead_to_contract: null, avg_days_contract_to_closing: null },
        },
      },
    });
    renderAt(<Overview />);
    expect(await screen.findByLabelText("Spend today")).toHaveTextContent("$0.03");
  });
});
