import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi, renderAt } from "../testUtils";
import AskShelby from "./AskShelby";

afterEach(() => vi.unstubAllGlobals());

describe("AskShelby", () => {
  it("the ask-shelby drawer posts to /chat and shows the reply", async () => {
    const calls = mockApi({ "POST /chat": { json: { reply: "Call the seller first." } } });
    renderAt(<AskShelby />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Ask Shelby" }));
    await user.type(screen.getByLabelText("Message"), "What next?");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Call the seller first.")).toBeInTheDocument();
    expect(calls[0]).toMatchObject({ method: "POST", path: "/chat", body: { messages: [{ role: "user", content: "What next?" }] } });
  });
});
