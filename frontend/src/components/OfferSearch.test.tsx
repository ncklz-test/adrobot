import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { mockFetch } from "../test/fetchMock";
import { OfferSearch } from "./OfferSearch";

const OFFERS = [
  { id: 18001, name: "Detoxin" },
  { id: 18002, name: "Dietonica" },
  { id: 18003, name: "Hondrexil" },
];

function mockOffers() {
  return mockFetch(({ url }) => {
    const q = new URL(url, "http://localhost").searchParams.get("q") ?? "";
    return {
      body: OFFERS.filter((o) => `${o.id} ${o.name}`.toLowerCase().includes(q.toLowerCase())),
    };
  });
}

describe("OfferSearch", () => {
  it("debounces the search by 300 ms and sends one request for the final text", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const requests = mockOffers();
    render(<OfferSearch label="Offer" onChange={() => {}} />);
    const input = screen.getByRole("combobox", { name: "Offer" });

    for (const text of ["d", "de", "det"]) {
      fireEvent.change(input, { target: { value: text } });
      act(() => vi.advanceTimersByTime(200));
    }
    expect(requests).toHaveLength(0);
    act(() => vi.advanceTimersByTime(99));
    expect(requests).toHaveLength(0);
    act(() => vi.advanceTimersByTime(1));
    expect(requests.map((r) => r.url)).toEqual(["/api/offers?q=det"]);

    vi.useRealTimers();
    expect(await screen.findByRole("option", { name: "18001 Detoxin" })).toBeTruthy();
    expect(screen.getAllByRole("option")).toHaveLength(1);
  });

  it("selects an offer with the keyboard and returns its id", async () => {
    mockOffers();
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<OfferSearch label="Offer" onChange={onChange} />);
    const input = screen.getByRole("combobox", { name: "Offer" }) as HTMLInputElement;

    await user.type(input, "d");
    await screen.findByRole("option", { name: "18002 Dietonica" });
    expect(input.getAttribute("aria-expanded")).toBe("true");

    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowUp}");
    const active = screen.getByRole("option", { name: "18002 Dietonica" });
    expect(active.getAttribute("aria-selected")).toBe("true");
    expect(input.getAttribute("aria-activedescendant")).toBe(active.id);

    await user.keyboard("{Enter}");
    expect(onChange).toHaveBeenLastCalledWith(18002);
    expect(input.value).toBe("18002 Dietonica");
    expect(screen.queryByRole("listbox")).toBeNull();

    await user.type(input, "x");
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("scrolls the highlighted option into view", async () => {
    mockOffers();
    // scrollIntoView is a no-op stub in jsdom (test/setup.ts): record which element each call scrolls.
    const scrolled: [string, unknown][] = [];
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function (
      this: Element,
      options,
    ) {
      scrolled.push([this.id, options]);
    });
    const user = userEvent.setup();
    render(<OfferSearch label="Offer" onChange={() => {}} />);

    await user.type(screen.getByRole("combobox", { name: "Offer" }), "d");
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(3);
    expect(scrolled).toEqual([]);

    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowUp}");
    const nearest = { block: "nearest" };
    expect(scrolled).toEqual([
      [options[0]?.id, nearest],
      [options[1]?.id, nearest],
      [options[0]?.id, nearest],
    ]);
  });

  it("closes the list on Escape without selecting", async () => {
    mockOffers();
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<OfferSearch label="Offer" onChange={onChange} />);

    await user.type(screen.getByRole("combobox", { name: "Offer" }), "1800");
    await screen.findByRole("listbox");
    await user.keyboard("{ArrowDown}{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("selects an offer with the mouse", async () => {
    mockOffers();
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<OfferSearch label="Offer" onChange={onChange} />);

    await user.type(screen.getByRole("combobox", { name: "Offer" }), "hon");
    await user.click(await screen.findByRole("option", { name: "18003 Hondrexil" }));
    expect(onChange).toHaveBeenLastCalledWith(18003);
  });

  it("says when nothing matches", async () => {
    mockOffers();
    const user = userEvent.setup();
    render(<OfferSearch label="Offer" onChange={() => {}} />);

    await user.type(screen.getByRole("combobox", { name: "Offer" }), "zzz");
    expect(await screen.findByText("No offers found")).toBeTruthy();
    expect(screen.queryByRole("option")).toBeNull();
  });
});
