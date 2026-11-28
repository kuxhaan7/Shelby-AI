import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeTask, mockApi, renderAt } from "../testUtils";
import Tasks from "./Tasks";

afterEach(() => vi.unstubAllGlobals());

describe("Tasks", () => {
  it("a version conflict on a task offers Reload, which refetches", async () => {
    let gets = 0;
    mockApi({
      "GET /estates/tasks": () => {
        gets += 1;
        return { json: [makeTask()] };
      },
      "PATCH /estates/tasks/t1": { status: 409, json: { detail: "conflict", current_version: 3 } },
    });
    renderAt(<Tasks />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Mark done: Call the seller" }));
    expect(await screen.findByText("This changed elsewhere. Reload to continue.")).toBeInTheDocument();
    const before = gets;
    await user.click(screen.getByRole("button", { name: "Reload" }));
    await vi.waitFor(() => expect(gets).toBeGreaterThan(before));
  });

  it("marks a task done and adds a task", async () => {
    const calls = mockApi({
      "GET /estates/tasks": { json: [makeTask(), makeTask({ id: "t2", title: "Old one", status: "done" })] },
      "PATCH /estates/tasks/t1": { json: makeTask({ status: "done", version: 2 }) },
      "POST /estates/tasks": { status: 201, json: makeTask({ id: "t3" }) },
    });
    renderAt(<Tasks />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Mark done: Call the seller" }));
    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ expected_version: 1, status: "done" }),
    );
    expect(screen.getByText("Old one")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Task title"), "Order title search");
    await user.click(screen.getByRole("button", { name: "Add task" }));
    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ title: "Order title search", assignee: "kushaan" }),
    );
  });
});
