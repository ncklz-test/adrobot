import { describe, expect, it, vi } from "vitest";
import {
  ApiError,
  addOffer,
  cancelStream,
  createCampaign,
  fetchCampaign,
  getCampaign,
  getConfig,
  getHealth,
  listCampaigns,
  offerLabel,
  pinOffer,
  pushStream,
  removeOffer,
  restoreOffer,
  searchOffers,
} from "./api";
import { mockFetch } from "./test/fetchMock";

describe("offerLabel", () => {
  it("prefixes the id unless the Keitaro name already starts with it", () => {
    expect(offerLabel({ id: 3749, name: "Miaflow [BEAUTY-RO-BE_0009]" })).toBe(
      "3749 Miaflow [BEAUTY-RO-BE_0009]",
    );
    expect(offerLabel({ id: 18006, name: "18006 Keto Light [pl es -]" })).toBe(
      "18006 Keto Light [pl es -]",
    );
    expect(offerLabel({ id: 1800, name: "18006 Keto Light" })).toBe("1800 18006 Keto Light");
  });
});

describe("api client", () => {
  it("calls every endpoint with the right method, path, Content-Type and body", async () => {
    const requests = mockFetch(() => ({ body: {} }));
    await getHealth();
    await getConfig();
    await searchOffers("a b&c");
    await listCampaigns();
    await createCampaign({ name: "N", geo: "MX", offer_id: 7 });
    await getCampaign(5);
    await fetchCampaign(5);
    await addOffer(11, 7);
    await removeOffer(11, 7);
    await restoreOffer(11, 7);
    await pinOffer(11, 7, true);
    await pushStream(11);
    await cancelStream(11);
    expect(requests.map((r) => [r.method, r.url, r.contentType, r.body])).toEqual([
      ["GET", "/api/health", null, undefined],
      ["GET", "/api/config", null, undefined],
      ["GET", "/api/offers?q=a%20b%26c", null, undefined],
      ["GET", "/api/campaigns", null, undefined],
      ["POST", "/api/campaigns", "application/json", { name: "N", geo: "MX", offer_id: 7 }],
      ["GET", "/api/campaigns/5", null, undefined],
      ["POST", "/api/campaigns/5/fetch", "application/json", undefined],
      ["POST", "/api/streams/11/offers", "application/json", { offer_id: 7 }],
      ["POST", "/api/streams/11/offers/7/remove", "application/json", undefined],
      ["POST", "/api/streams/11/offers/7/restore", "application/json", undefined],
      ["POST", "/api/streams/11/offers/7/pin", "application/json", { pinned: true }],
      ["POST", "/api/streams/11/push", "application/json", undefined],
      ["POST", "/api/streams/11/cancel", "application/json", undefined],
    ]);
  });

  it("raises ApiError with the string detail", async () => {
    mockFetch(() => ({ status: 409, body: { detail: "Shares sum to 90, not 100" } }));
    const error = await pushStream(1).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).message).toBe("Shares sum to 90, not 100");
    expect((error as ApiError).issues).toEqual([]);
  });

  it("collects FastAPI 422 validation issues", async () => {
    mockFetch(() => ({
      status: 422,
      body: {
        detail: [
          { loc: ["body", "name"], msg: "Name must not be empty", type: "value_error" },
          { loc: ["body", "geo"], msg: "Unknown country code: XX", type: "value_error" },
        ],
      },
    }));
    const error = (await createCampaign({ name: "", geo: "XX", offer_id: 1 }).catch(
      (e: unknown) => e,
    )) as ApiError;
    expect(error.status).toBe(422);
    expect(error.issues).toEqual([
      { loc: ["body", "name"], msg: "Name must not be empty" },
      { loc: ["body", "geo"], msg: "Unknown country code: XX" },
    ]);
    expect(error.message).toBe("Name must not be empty; Unknown country code: XX");
  });

  it("reports a non-JSON error response by its status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("<html>Bad Gateway</html>", { status: 502 })),
    );
    const error = (await listCampaigns().catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("Request failed: HTTP 502");
  });

  it("reports a network failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    const error = (await getConfig().catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toBe("Cannot reach the backend: Failed to fetch");
  });
});
