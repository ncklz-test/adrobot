import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { CampaignState, OfferState, StreamState } from "../api";
import { type MockResponse, mockFetch, type RecordedRequest } from "../test/fetchMock";
import { CampaignEditor } from "./CampaignEditor";

function offer(id: number, name: string, share: number, extra: Partial<OfferState> = {}) {
  return {
    id,
    name,
    share,
    pinned: false,
    status: "active",
    state: "active",
    ...extra,
  } satisfies OfferState;
}

const GEO_STREAM: StreamState = {
  id: 1173,
  name: "Geo MX → Google",
  type: "regular",
  position: 1,
  has_offers: false,
  dirty: false,
  offers: [],
};

const OFFERS_STREAM: StreamState = {
  id: 1174,
  name: "Offers",
  type: "regular",
  position: 2,
  has_offers: true,
  dirty: false,
  offers: [
    offer(18001, "Detoxin", 34),
    offer(18002, "Dietonica", 33),
    offer(18003, "Hondrexil", 33),
  ],
};

const CAMPAIGN: CampaignState = {
  id: 647,
  name: "Spring push",
  alias: "364899be",
  keitaro_admin_url: "https://kt.example.test/admin/#!/campaign.editor/647",
  streams: [GEO_STREAM, OFFERS_STREAM],
};

/** OFFERS_STREAM after Remove 18002: unpublished, 18002 at the bottom, grey. */
const AFTER_REMOVE: StreamState = {
  ...OFFERS_STREAM,
  dirty: true,
  offers: [
    offer(18001, "Detoxin", 50),
    offer(18003, "Hondrexil", 50),
    offer(18002, "Dietonica", 0, { status: "removed" }),
  ],
};

type Handler = (request: RecordedRequest) => MockResponse | Promise<MockResponse> | undefined;

function setup(handler: Handler, campaign: CampaignState | null = CAMPAIGN) {
  const requests = mockFetch((request) => {
    if (request.method === "GET" && request.url === "/api/campaigns/647") {
      return campaign ? { body: campaign } : { status: 404, body: { detail: "Not loaded" } };
    }
    return handler(request);
  });
  render(
    <MemoryRouter initialEntries={["/campaigns/647"]}>
      <Routes>
        <Route path="/campaigns/:id" element={<CampaignEditor />} />
      </Routes>
    </MemoryRouter>,
  );
  return { requests, user: userEvent.setup() };
}

const posts = (requests: RecordedRequest[]) =>
  requests.filter((r) => r.method === "POST").map((r) => [r.url, r.body]);

function streamBody(title: string): HTMLElement {
  const body = screen.getByText(title).closest("tbody");
  if (!body) throw new Error(`No stream ${title}`);
  return body;
}

function offerRow(label: string): HTMLElement {
  const row = screen.getByText(label).closest("tr");
  if (!row) throw new Error(`No row ${label}`);
  return row;
}

const rowTexts = (body: HTMLElement) =>
  within(body)
    .getAllByRole("row")
    .slice(1)
    .filter((row) => row.querySelectorAll("td").length === 3)
    .map((row) => [...row.querySelectorAll("td")].slice(0, 2).map((cell) => cell.textContent));

describe("CampaignEditor", () => {
  it("renders the campaign like the original: header-only stream and an offers stream", async () => {
    setup(() => undefined);
    expect(await screen.findByRole("heading", { name: "Spring push" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Fetch streams from KT" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "View in KT" }).getAttribute("href")).toBe(
      CAMPAIGN.keitaro_admin_url,
    );
    const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual(["Offer", "Share", "Actions"]);

    const geo = streamBody("Stream: Geo MX → Google (#1)");
    expect(within(geo).getByText("regular, stream_id 1173")).toBeTruthy();
    expect(within(geo).getAllByRole("row")).toHaveLength(1);
    expect(within(geo).queryByRole("button")).toBeNull();

    const offers = streamBody("Stream: Offers (#2)");
    expect(within(offers).getByText("regular, stream_id 1174")).toBeTruthy();
    expect(rowTexts(offers)).toEqual([
      ["18001 Detoxin", "34%"],
      ["18002 Dietonica", "33%"],
      ["18003 Hondrexil", "33%"],
    ]);
    expect(within(offers).getAllByRole("button", { name: "Remove" })).toHaveLength(3);
    expect(within(offers).getAllByRole("button", { name: "Pin share" })).toHaveLength(3);
    expect(within(offers).getByRole("combobox", { name: "Offer to add" })).toBeTruthy();
    expect(within(offers).getByRole("button", { name: "Add" })).toBeTruthy();
    expect(within(offers).queryByRole("button", { name: "Push to KT" })).toBeNull();
    expect(within(offers).queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(offers.classList.contains("dirty")).toBe(false);
  });

  it("hides View in KT when there is no admin URL", async () => {
    setup(() => undefined, { ...CAMPAIGN, keitaro_admin_url: null });
    await screen.findByRole("heading", { name: "Spring push" });
    expect(screen.queryByRole("link", { name: "View in KT" })).toBeNull();
  });

  it("marks disabled offers", async () => {
    const stream = {
      ...OFFERS_STREAM,
      offers: [offer(18001, "Detoxin", 100, { state: "disabled" })],
    };
    setup(() => undefined, { ...CAMPAIGN, streams: [stream] });
    expect(await screen.findByText("18001 Detoxin (disabled)")).toBeTruthy();
  });

  it("Remove posts to the stream and re-renders it yellow with a grey removed row", async () => {
    const { requests, user } = setup(({ url }) =>
      url === "/api/streams/1174/offers/18002/remove" ? { body: AFTER_REMOVE } : undefined,
    );
    await screen.findByText("18002 Dietonica");
    await user.click(within(offerRow("18002 Dietonica")).getByRole("button", { name: "Remove" }));

    await screen.findByText("18002 Dietonica (removed)");
    const removed = offerRow("18002 Dietonica (removed)");
    expect(posts(requests)).toEqual([["/api/streams/1174/offers/18002/remove", undefined]]);
    expect(removed.classList.contains("removed")).toBe(true);
    expect(within(removed).getByRole("button", { name: "Bring back" })).toBeTruthy();
    expect(within(removed).queryByRole("button", { name: "Remove" })).toBeNull();
    expect(within(removed).queryByRole("button", { name: "Pin share" })).toBeNull();

    const offers = streamBody("Stream: Offers (#2)");
    expect(offers.classList.contains("dirty")).toBe(true);
    expect(rowTexts(offers)).toEqual([
      ["18001 Detoxin", "50%"],
      ["18003 Hondrexil", "50%"],
      ["18002 Dietonica (removed)", "0%"],
    ]);
    expect(within(offers).getByRole("button", { name: "Push to KT" })).toBeTruthy();
    expect(within(offers).getByRole("button", { name: "Cancel" })).toBeTruthy();
  });

  it("Bring back posts restore and re-renders from the response", async () => {
    const { requests, user } = setup(
      ({ url }) =>
        url === "/api/streams/1174/offers/18002/restore"
          ? { body: { ...OFFERS_STREAM, dirty: false } }
          : undefined,
      { ...CAMPAIGN, streams: [GEO_STREAM, AFTER_REMOVE] },
    );
    await user.click(await screen.findByRole("button", { name: "Bring back" }));

    expect(await screen.findByText("18002 Dietonica")).toBeTruthy();
    expect(posts(requests)).toEqual([["/api/streams/1174/offers/18002/restore", undefined]]);
    expect(screen.queryByRole("button", { name: "Bring back" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Push to KT" })).toBeNull();
  });

  it("Pin posts the new pinned flag and shows the pressed toggle", async () => {
    const pinned: StreamState = {
      ...OFFERS_STREAM,
      offers: [offer(18001, "Detoxin", 34, { pinned: true }), ...OFFERS_STREAM.offers.slice(1)],
    };
    const { requests, user } = setup(({ url }) =>
      url === "/api/streams/1174/offers/18001/pin" ? { body: pinned } : undefined,
    );
    await screen.findByText("18001 Detoxin");
    await user.click(within(offerRow("18001 Detoxin")).getByRole("button", { name: "Pin share" }));

    const toggle = await within(offerRow("18001 Detoxin")).findByRole("button", {
      name: "Unpin share",
    });
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect(posts(requests)).toEqual([["/api/streams/1174/offers/18001/pin", { pinned: true }]]);
    expect(streamBody("Stream: Offers (#2)").classList.contains("dirty")).toBe(false);

    await user.click(toggle);
    expect(posts(requests)[1]).toEqual(["/api/streams/1174/offers/18001/pin", { pinned: false }]);
  });

  it("Push to KT publishes the stream", async () => {
    const { requests, user } = setup(
      ({ url }) =>
        url === "/api/streams/1174/push" ? { body: { ...AFTER_REMOVE, dirty: false } } : undefined,
      { ...CAMPAIGN, streams: [GEO_STREAM, AFTER_REMOVE] },
    );
    await user.click(await screen.findByRole("button", { name: "Push to KT" }));

    await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Push to KT" })).toBeNull());
    expect(posts(requests)).toEqual([["/api/streams/1174/push", undefined]]);
    expect(streamBody("Stream: Offers (#2)").classList.contains("dirty")).toBe(false);
    expect(screen.getByRole("button", { name: "Bring back" })).toBeTruthy();
  });

  it("Cancel reverts the stream from the response", async () => {
    const { requests, user } = setup(
      ({ url }) => (url === "/api/streams/1174/cancel" ? { body: OFFERS_STREAM } : undefined),
      { ...CAMPAIGN, streams: [GEO_STREAM, AFTER_REMOVE] },
    );
    await user.click(await screen.findByRole("button", { name: "Cancel" }));

    expect(await screen.findByText("18002 Dietonica")).toBeTruthy();
    expect(posts(requests)).toEqual([["/api/streams/1174/cancel", undefined]]);
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("Add posts the selected offer and shows the recalculated shares", async () => {
    const added: StreamState = {
      ...OFFERS_STREAM,
      dirty: true,
      offers: [
        offer(18001, "Detoxin", 25),
        offer(18002, "Dietonica", 25),
        offer(18003, "Hondrexil", 25),
        offer(18004, "Keto Light", 25),
      ],
    };
    const { requests, user } = setup(({ method, url }) => {
      if (method === "GET" && url.startsWith("/api/offers")) {
        return { body: [{ id: 18004, name: "Keto Light" }] };
      }
      return url === "/api/streams/1174/offers" ? { body: added } : undefined;
    });
    await screen.findByText("Stream: Offers (#2)");
    const offers = streamBody("Stream: Offers (#2)");
    const add = within(offers).getByRole("button", { name: "Add" }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);

    await user.type(within(offers).getByRole("combobox", { name: "Offer to add" }), "keto");
    await user.click(await screen.findByRole("option", { name: "18004 Keto Light" }));
    await user.click(add);

    expect(await screen.findByText("18004 Keto Light")).toBeTruthy();
    expect(posts(requests)).toEqual([["/api/streams/1174/offers", { offer_id: 18004 }]]);
    expect(rowTexts(streamBody("Stream: Offers (#2)")).map(([, share]) => share)).toEqual([
      "25%",
      "25%",
      "25%",
      "25%",
    ]);
    const search = within(offers).getByRole("combobox", {
      name: "Offer to add",
    }) as HTMLInputElement;
    expect(search.value).toBe("");
  });

  it("shows a 409 error next to the stream", async () => {
    const { user } = setup(
      ({ url }) =>
        url === "/api/streams/1174/push"
          ? { status: 409, body: { detail: "Shares of active offers sum to 90, not 100" } }
          : undefined,
      { ...CAMPAIGN, streams: [GEO_STREAM, AFTER_REMOVE] },
    );
    await user.click(await screen.findByRole("button", { name: "Push to KT" }));

    const alert = await within(streamBody("Stream: Offers (#2)")).findByRole("alert");
    expect(alert.textContent).toBe("Shares of active offers sum to 90, not 100");
    expect(screen.getByRole("button", { name: "Push to KT" })).toBeTruthy();
  });

  it("disables the stream's buttons while its request is in flight", async () => {
    let respond: (response: MockResponse) => void = () => {};
    const { user } = setup(({ url }) =>
      url === "/api/streams/1174/offers/18002/remove"
        ? new Promise<MockResponse>((resolve) => {
            respond = resolve;
          })
        : undefined,
    );
    await screen.findByText("18002 Dietonica");
    await user.click(within(offerRow("18002 Dietonica")).getByRole("button", { name: "Remove" }));

    const buttons = () =>
      within(streamBody("Stream: Offers (#2)")).getAllByRole("button") as HTMLButtonElement[];
    expect(buttons().every((button) => button.disabled)).toBe(true);

    respond({ body: AFTER_REMOVE });
    await screen.findByText("18002 Dietonica (removed)");
    const enabled = buttons().filter((button) => button.textContent !== "Add");
    expect(enabled.every((button) => !button.disabled)).toBe(true);
  });

  it("Fetch replaces the whole campaign without asking when nothing is dirty", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const fetched: CampaignState = { ...CAMPAIGN, name: "Spring push v2", streams: [GEO_STREAM] };
    const { requests, user } = setup(({ url }) =>
      url === "/api/campaigns/647/fetch" ? { body: fetched } : undefined,
    );
    await user.click(await screen.findByRole("button", { name: "Fetch streams from KT" }));

    expect(await screen.findByRole("heading", { name: "Spring push v2" })).toBeTruthy();
    expect(screen.queryByText("Stream: Offers (#2)")).toBeNull();
    expect(posts(requests)).toEqual([["/api/campaigns/647/fetch", undefined]]);
    expect(confirm).not.toHaveBeenCalled();
  });

  it("Fetch asks for confirmation when a stream is dirty", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const { requests, user } = setup(
      ({ url }) => (url === "/api/campaigns/647/fetch" ? { body: CAMPAIGN } : undefined),
      { ...CAMPAIGN, streams: [GEO_STREAM, AFTER_REMOVE] },
    );
    const fetchButton = await screen.findByRole("button", { name: "Fetch streams from KT" });

    await user.click(fetchButton);
    expect(confirm).toHaveBeenCalledWith("Unpublished changes will be lost. Fetch anyway?");
    expect(posts(requests)).toEqual([]);

    confirm.mockReturnValue(true);
    await user.click(fetchButton);
    await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Push to KT" })).toBeNull());
    expect(posts(requests)).toEqual([["/api/campaigns/647/fetch", undefined]]);
  });

  it("offers Fetch when the campaign has not been loaded yet", async () => {
    const { requests, user } = setup(
      ({ url }) => (url === "/api/campaigns/647/fetch" ? { body: CAMPAIGN } : undefined),
      null,
    );
    expect(await screen.findByText("This campaign has not been loaded yet.")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Fetch streams from KT" }));

    expect(await screen.findByRole("heading", { name: "Spring push" })).toBeTruthy();
    expect(screen.queryByText("This campaign has not been loaded yet.")).toBeNull();
    expect(screen.getByText("Stream: Offers (#2)")).toBeTruthy();
    expect(posts(requests)).toEqual([["/api/campaigns/647/fetch", undefined]]);
  });
});
