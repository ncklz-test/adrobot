"""End to end: the built frontend in headless Chromium, the backend and the fake Keitaro, all over
real HTTP. The frontend is built once per run; each test starts both servers on free ports.

Needs the frontend dependencies (``npm --prefix frontend ci``) and the browser
(``uv run playwright install --only-shell chromium``).
"""

import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType

import pytest
import uvicorn
from conftest import create_schema, make_settings
from fake_keitaro import DOMAIN_ID, FakeKeitaro, create_fake_keitaro
from fastapi import FastAPI
from playwright.sync_api import Locator, Page, expect

from adrobot.api import create_app

ROOT = Path(__file__).resolve().parents[1]
OFFERS_STREAM = 1172  # the seed campaign's offers stream: 18001/18002/18003 at 34/33/33
NEW = 18010
DIRTY = re.compile(r"\bdirty\b")

pytestmark = pytest.mark.e2e


class Server:
    """A uvicorn server in a background thread, on a free port of 127.0.0.1."""

    def __init__(self, app: FastAPI) -> None:
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", ws="none")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def __enter__(self) -> str:
        self._thread.start()
        deadline = time.monotonic() + 10
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("the test server did not start")
            time.sleep(0.01)
        port = self._server.servers[0].sockets[0].getsockname()[1]
        return f"http://127.0.0.1:{port}"

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)


@pytest.fixture(scope="session")
def frontend_dist(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The current frontend sources built into a temporary directory."""
    out = tmp_path_factory.mktemp("dist")
    npm = shutil.which("npm")
    if npm is None:
        pytest.fail("npm is needed to build the frontend")
    build = subprocess.run(  # noqa: S603 - fixed arguments, npm from PATH
        [npm, "--prefix", "frontend", "run", "build", "--", "--outDir", str(out), "--emptyOutDir"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if build.returncode != 0:
        pytest.fail(f"frontend build failed:\n{build.stdout}\n{build.stderr}")
    return out


@pytest.fixture
def servers(tmp_path: Path, kt: FakeKeitaro, frontend_dist: Path) -> Iterator[tuple[str, str]]:
    """``(app URL, Keitaro URL)``: the app serving the built frontend, against the fake Keitaro."""
    with Server(create_fake_keitaro(kt)) as keitaro_url:
        settings = make_settings(
            tmp_path,
            keitaro_url=keitaro_url,
            keitaro_domain=str(DOMAIN_ID),  # as on the test stand, which names its domain by ID
            frontend_dist=frontend_dist,
        )
        create_schema(settings)
        with Server(create_app(settings)) as app_url:
            yield app_url, keitaro_url


def pick_offer(page: Page, combobox: Locator, offer_id: int) -> None:
    combobox.fill(str(offer_id))
    page.get_by_role("option", name=re.compile(rf"^{offer_id} ")).click()


def offer_row(stream: Locator, offer_id: int) -> Locator:
    return stream.locator("tr").filter(has=stream.page.locator("td", has_text=f"{offer_id} "))


def test_e2e_create_a_campaign_and_open_it_in_the_editor(
    page: Page, servers: tuple[str, str], kt: FakeKeitaro
) -> None:
    app_url, keitaro_url = servers
    page.goto(app_url)
    page.get_by_label("Name", exact=True).fill("E2E campaign")
    page.get_by_label("Geo", exact=True).fill("au, mx")
    pick_offer(page, page.get_by_label("Offer", exact=True), 18005)
    page.get_by_role("button", name="Create").click()

    created = page.get_by_role("region", name="Campaign created")
    expect(created).to_be_visible()
    campaign_id = max(kt.campaigns)
    expect(created).to_contain_text(str(campaign_id))
    geo_stream, offers_stream = (call.json for call in kt.calls("POST", "/streams"))
    assert geo_stream["filters"] == [{"name": "country", "mode": "accept", "payload": ["AU", "MX"]}]
    assert offers_stream["offers"] == [{"offer_id": 18005, "share": 100, "state": "active"}]
    assert kt.calls("POST", "/campaigns")[0].json["domain_id"] == DOMAIN_ID

    page.get_by_role("link", name="Open in editor").click()
    expect(page).to_have_url(f"{app_url}/campaigns/{campaign_id}")
    expect(page.get_by_role("link", name="View in KT")).to_have_attribute(
        "href", f"{keitaro_url}/admin/#!/campaign.editor/{campaign_id}"
    )
    expect(page.locator("td.share")).to_have_text(["100%"])


def test_e2e_invalid_geo_is_shown_under_its_field(
    page: Page, servers: tuple[str, str], kt: FakeKeitaro
) -> None:
    app_url, _ = servers
    page.goto(app_url)
    page.get_by_label("Name", exact=True).fill("E2E campaign")
    page.get_by_label("Geo", exact=True).fill("AU, XX")
    pick_offer(page, page.get_by_label("Offer", exact=True), 18005)
    page.get_by_role("button", name="Create").click()

    expect(page.locator("#campaign-geo-error")).to_contain_text("Unknown country code: XX")
    expect(page.get_by_label("Geo", exact=True)).to_have_attribute("aria-invalid", "true")
    assert kt.calls("POST", "/campaigns") == []


def test_e2e_editor_fetch_add_cancel_pin_remove_push_bring_back(
    page: Page, servers: tuple[str, str], kt: FakeKeitaro
) -> None:
    app_url, _ = servers
    page.goto(f"{app_url}/campaigns")
    page.get_by_role("link", name="campaign 2").click()
    expect(page.get_by_text("This campaign has not been loaded yet.")).to_be_visible()
    page.get_by_role("button", name="Fetch streams from KT").click()

    stream = page.locator("tbody.stream", has_text=f"stream_id {OFFERS_STREAM}")
    shares = stream.locator("td.share")
    expect(shares).to_have_text(["34%", "33%", "33%"])

    # Add: 25 x 4, and the stream turns unpublished (yellow) with Push to KT and Cancel.
    pick_offer(page, stream.get_by_role("combobox", name="Offer to add"), NEW)
    stream.get_by_role("button", name="Add").click()
    expect(shares).to_have_text(["25%"] * 4)
    expect(stream).to_have_class(DIRTY)

    # Cancel: back to what Keitaro has.
    stream.get_by_role("button", name="Cancel").click()
    expect(shares).to_have_text(["34%", "33%", "33%"])
    expect(stream).not_to_have_class(DIRTY)

    # Add again, pin 18001 at 25%, remove 18002: the other two get 38 and 37.
    pick_offer(page, stream.get_by_role("combobox", name="Offer to add"), NEW)
    stream.get_by_role("button", name="Add").click()
    expect(shares).to_have_text(["25%"] * 4)
    offer_row(stream, 18001).get_by_role("button", name="Pin share").click()
    expect(offer_row(stream, 18001).get_by_role("button", name="Unpin share")).to_be_visible()
    offer_row(stream, 18002).get_by_role("button", name="Remove").click()
    expect(shares).to_have_text(["38%", "37%", "25%", "0%"])
    expect(offer_row(stream, 18002)).to_contain_text("(removed)")

    # Push: Keitaro gets the three active offers; the stream is published again.
    stream.get_by_role("button", name="Push to KT").click()
    expect(stream).not_to_have_class(DIRTY)
    kt_shares = {link["offer_id"]: link["share"] for link in kt.streams[OFFERS_STREAM]["offers"]}
    assert kt_shares == {NEW: 38, 18003: 37, 18001: 25}

    # Bring back the removed offer: the pin keeps 25%, the rest share 75%.
    offer_row(stream, 18002).get_by_role("button", name="Bring back").click()
    expect(shares).to_have_text(["25%"] * 4)
    expect(stream).to_have_class(DIRTY)
