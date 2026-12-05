import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

function mockMe(role: "anonymous" | "viewer" | "owner", email: string | null = null) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) =>
      input === "/auth/me"
        ? new Response(JSON.stringify({ role, email }), { status: 200, headers: { "Content-Type": "application/json" } })
        : new Response(JSON.stringify({ detail: "Not found." }), { status: 404 }),
    ),
  );
}

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("App", () => {
  it("shows a sign-in link when /auth/me says anonymous", async () => {
    mockMe("anonymous");
    renderApp();
    const link = await screen.findByRole("link", { name: /sign in/i });
    expect(link).toHaveAttribute("href", "/auth/login");
  });

  it("shows a not-allowed message for a viewer", async () => {
    mockMe("viewer", "guest@example.com");
    renderApp();
    expect(await screen.findByText(/owner-only/i)).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("renders every navigation item for the owner", async () => {
    mockMe("owner", "boss@example.com");
    renderApp();
    const nav = await screen.findByRole("navigation");
    for (const name of ["Sellers", "Overview", "Deals", "Tasks", "Approvals", "Agents", "Knowledge", "Automations", "Usage & Models", "Memory", "Settings"]) {
      expect(nav).toHaveTextContent(name);
      expect(screen.getByRole("link", { name })).toBeInTheDocument();
    }
  });

  it("shows an error quickly when /auth/me cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("down", { status: 500 })));
    const client = new QueryClient(); // default options: App itself must disable the retry
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <App />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Could not reach the server.", {}, { timeout: 500 })).toBeInTheDocument();
  });

  it("placeholder pages say which phase they arrive in", async () => {
    mockMe("owner", "boss@example.com");
    renderApp();
    const user = userEvent.setup();
    const phases: [string, number][] = [["Knowledge", 3], ["Automations", 2], ["Usage & Models", 2], ["Memory", 2], ["Settings", 2]];
    for (const [name, phase] of phases) {
      await user.click(await screen.findByRole("link", { name }));
      expect(await screen.findByRole("heading", { name })).toBeInTheDocument();
      expect(screen.getByText(`Coming in phase ${phase}`)).toBeInTheDocument();
    }
  });
});
