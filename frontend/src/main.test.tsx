import { act, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { mockFetch } from "./test/fetchMock";

describe("main", () => {
  it("loads the campaign list once per visit (every load is a Keitaro call)", async () => {
    const requests = mockFetch(({ url }) => {
      if (url === "/api/config") {
        return { body: { keitaro_configured: true, keitaro_admin_url: null } };
      }
      if (url === "/api/campaigns") {
        return { body: [{ id: 647, name: "Spring push", alias: "a1" }] };
      }
      return undefined;
    });
    document.body.innerHTML = '<div id="root"></div>';
    window.history.pushState({}, "", "/campaigns");

    await act(async () => {
      await import("./main");
    });
    expect(await screen.findByRole("link", { name: "Spring push" })).toBeTruthy();
    expect(requests.map((r) => r.url).sort()).toEqual(["/api/campaigns", "/api/config"]);
  });
});
