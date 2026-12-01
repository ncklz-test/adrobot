import { render, screen } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { type MockResponse, mockFetch } from "../test/fetchMock";
import { CreateCampaign } from "./CreateCampaign";

const CREATED = {
  id: 647,
  name: "Spring push",
  alias: "364899be",
  url: "https://in.example.test/364899be",
  streams: [],
};

function setup(onCreate: (body: unknown) => MockResponse | Promise<MockResponse>) {
  const requests = mockFetch(({ method, url, body }) => {
    if (method === "GET" && url.startsWith("/api/offers")) {
      return { body: [{ id: 18001, name: "Detoxin" }] };
    }
    if (method === "POST" && url === "/api/campaigns") return onCreate(body);
    return undefined;
  });
  render(
    <MemoryRouter>
      <CreateCampaign />
    </MemoryRouter>,
  );
  return { requests, user: userEvent.setup() };
}

async function fillForm(user: UserEvent) {
  await user.type(screen.getByLabelText("Name"), "Spring push");
  await user.type(screen.getByLabelText("Geo"), "mx, au");
  await user.type(screen.getByLabelText("Offer"), "det");
  await user.click(await screen.findByRole("option", { name: "18001 Detoxin" }));
}

function errorFor(input: HTMLElement): string {
  const id = input.getAttribute("aria-describedby");
  return (id && document.getElementById(id)?.textContent) || "";
}

describe("CreateCampaign", () => {
  it("renders the form fields", () => {
    setup(() => ({ status: 201, body: CREATED }));
    expect(screen.getByRole("heading", { name: "New campaign" })).toBeTruthy();
    expect(screen.getByLabelText("Geo").getAttribute("placeholder")).toBe("MX,AU,RO,...");
    expect(screen.getByRole("combobox", { name: "Offer" })).toBeTruthy();
  });

  it("posts name, geo and offer id and shows the created campaign", async () => {
    const { requests, user } = setup(() => ({ status: 201, body: CREATED }));
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create" }));

    const link = await screen.findByRole("link", { name: CREATED.url });
    expect(link.getAttribute("href")).toBe(CREATED.url);
    expect(requests.filter((r) => r.method === "POST")).toEqual([
      {
        method: "POST",
        url: "/api/campaigns",
        contentType: "application/json",
        body: { name: "Spring push", geo: "mx, au", offer_id: 18001 },
      },
    ]);
    const result = screen.getByRole("region", { name: "Campaign created" });
    expect(result.textContent).toContain("647");
    expect(result.textContent).toContain("Spring push");
    expect(result.textContent).toContain("364899be");
    const editor = screen.getByRole("link", { name: "Open in editor" });
    expect(editor.getAttribute("href")).toBe("/campaigns/647");
  });

  it("clears the form after a create so a second click cannot duplicate the campaign", async () => {
    const { requests, user } = setup(() => ({ status: 201, body: CREATED }));
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create" }));
    await screen.findByRole("region", { name: "Campaign created" });

    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Geo") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Offer") as HTMLInputElement).value).toBe("");
    await user.click(screen.getByRole("button", { name: "Create" }));
    expect(screen.getByText("Select an offer.")).toBeTruthy();
    expect(requests.filter((r) => r.method === "POST")).toHaveLength(1);
  });

  it("disables Create while the request is in flight", async () => {
    let respond: (response: MockResponse) => void = () => {};
    const { user } = setup(() => new Promise<MockResponse>((resolve) => (respond = resolve)));
    await fillForm(user);
    const create = screen.getByRole("button", { name: "Create" }) as HTMLButtonElement;
    await user.click(create);
    expect(create.disabled).toBe(true);

    respond({ status: 201, body: CREATED });
    await screen.findByRole("region", { name: "Campaign created" });
    expect(create.disabled).toBe(false);
  });

  it("shows 422 errors next to the fields they name", async () => {
    const { user } = setup(() => ({
      status: 422,
      body: {
        detail: [
          { loc: ["body", "name"], msg: "Name must not be empty", type: "value_error" },
          { loc: ["body", "geo"], msg: "Unknown country code: XX", type: "value_error" },
          { loc: ["body"], msg: "Something else is wrong", type: "value_error" },
        ],
      },
    }));
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create" }));

    expect((await screen.findByRole("alert")).textContent).toContain("Something else is wrong");
    expect(errorFor(screen.getByLabelText("Name"))).toBe("Name must not be empty");
    expect(errorFor(screen.getByLabelText("Geo"))).toBe("Unknown country code: XX");
    expect(screen.getByLabelText("Geo").getAttribute("aria-invalid")).toBe("true");
    expect(screen.queryByRole("region", { name: "Campaign created" })).toBeNull();
  });

  it("shows a backend error message", async () => {
    const { user } = setup(() => ({
      status: 502,
      body: { detail: "Keitaro error: domain not found (KEITARO_DOMAIN=in.example.test)" },
    }));
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create" }));

    expect((await screen.findByRole("alert")).textContent).toContain(
      "Keitaro error: domain not found (KEITARO_DOMAIN=in.example.test)",
    );
  });

  it("asks for an offer before sending", async () => {
    const { requests, user } = setup(() => ({ status: 201, body: CREATED }));
    await user.type(screen.getByLabelText("Name"), "Spring push");
    await user.click(screen.getByRole("button", { name: "Create" }));

    expect(errorFor(screen.getByLabelText("Offer"))).toBe("Select an offer.");
    expect(requests).toEqual([]);
  });
});
