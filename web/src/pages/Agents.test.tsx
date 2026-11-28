import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi, renderAt } from "../testUtils";
import Agents from "./Agents";

afterEach(() => vi.unstubAllGlobals());

describe("Agents", () => {
  it("lists definitions read-only", async () => {
    mockApi({
      "GET /estates/agents": {
        json: [{ name: "acquisitions", role_prompt: "secret prompt", model: null, allowed_tools: ["web_search"], stages: ["lead", "offer"] }],
      },
    });
    renderAt(<Agents />);
    expect(await screen.findByText("acquisitions")).toBeInTheDocument();
    expect(screen.getByText("Lead, Offer")).toBeInTheDocument();
    expect(screen.getByText("web_search")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
