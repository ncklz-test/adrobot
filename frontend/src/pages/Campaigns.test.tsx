import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { type MockResponse, mockFetch } from "../test/fetchMock";
import { Campaigns } from "./Campaigns";

const CAMPAIGNS = [
  { id: 647, name: "Spring push", alias: "364899be" },
  { id: 648, name: "Autumn sale", alias: "a1b2c3d4" },
  { id: 700, name: "Winter test", alias: "ffee0011" },
];

function setup(response: MockResponse) {
  const requests = mockFetch(({ method, url }) =>
    method === "GET" && url === "/api/campaigns" ? response : undefined,
  );
  render(
    <MemoryRouter>
      <Campaigns />
    </MemoryRouter>,
  );
  return requests;
}

function bodyRows(): HTMLElement[] {
  return screen.getAllByRole("row").slice(1);
}

describe("Campaigns", () => {
  it("lists campaigns with links to the editor", async () => {
    setup({ body: CAMPAIGNS });
    const link = await screen.findByRole("link", { name: "Spring push" });
    expect(link.getAttribute("href")).toBe("/campaigns/647");
    expect(bodyRows()).toHaveLength(3);
    const cells = within(bodyRows()[1] as HTMLElement)
      .getAllByRole("cell")
      .map((cell) => cell.textContent);
    expect(cells).toEqual(["648", "Autumn sale", "a1b2c3d4"]);
  });

  it("filters by id, name or alias", async () => {
    setup({ body: CAMPAIGNS });
    await screen.findByRole("link", { name: "Spring push" });
    const user = userEvent.setup();
    const filter = screen.getByRole("searchbox", { name: "Filter" });

    await user.type(filter, "SALE");
    expect(bodyRows().map((row) => row.textContent)).toEqual(["648Autumn salea1b2c3d4"]);

    await user.clear(filter);
    await user.type(filter, "ffee");
    expect(screen.getByRole("link", { name: "Winter test" })).toBeTruthy();
    expect(bodyRows()).toHaveLength(1);

    await user.clear(filter);
    await user.type(filter, "nothing like this");
    expect(screen.getByText("No campaigns match the filter.")).toBeTruthy();
  });

  it("shows an API error", async () => {
    setup({ status: 503, body: { detail: "Keitaro is not configured" } });
    expect((await screen.findByRole("alert")).textContent).toContain("Keitaro is not configured");
  });
});
