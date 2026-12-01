import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { type MockResponse, mockFetch } from "./test/fetchMock";

const BANNER =
  "Keitaro is not configured: set KEITARO_URL and KEITARO_API_KEY in .env and restart the backend.";

function setup(config: MockResponse, path = "/") {
  const requests = mockFetch(({ url }) => {
    if (url === "/api/config") return config;
    if (url === "/api/campaigns") return { body: [{ id: 647, name: "Spring push", alias: "a1" }] };
    return undefined;
  });
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
  return requests;
}

describe("App", () => {
  it("shows the banner when Keitaro is not configured", async () => {
    setup({ body: { keitaro_configured: false, keitaro_admin_url: null } });
    expect((await screen.findByRole("alert")).textContent).toBe(BANNER);
  });

  it("shows no banner when Keitaro is configured", async () => {
    const requests = setup({
      body: { keitaro_configured: true, keitaro_admin_url: "https://kt.example.test/admin" },
    });
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    expect(requests.map((r) => r.url)).toEqual(["/api/config"]);
    expect(screen.queryByText(BANNER)).toBeNull();
  });

  it("reports a config load failure", async () => {
    setup({ status: 500, body: { detail: "Internal Server Error" } });
    expect((await screen.findByRole("alert")).textContent).toContain("Internal Server Error");
  });

  it("navigates between New campaign and Campaigns", async () => {
    setup({ body: { keitaro_configured: true, keitaro_admin_url: null } });
    const user = userEvent.setup();
    expect(screen.getByRole("heading", { name: "New campaign" })).toBeTruthy();

    await user.click(screen.getByRole("link", { name: "Campaigns" }));
    expect(await screen.findByRole("link", { name: "Spring push" })).toBeTruthy();

    await user.click(screen.getByRole("link", { name: "New campaign" }));
    expect(screen.getByRole("heading", { name: "New campaign" })).toBeTruthy();
  });
});
