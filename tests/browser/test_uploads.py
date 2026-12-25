"""Uploading a video from the pages (#70): one that doesn't fit on the server's disk is refused with the
numbers before anything is created or replaced, from each place that uploads; and another website's page
can't make the browser change anything."""

import json
import os

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from scan_fixture import EMPTY  # noqa: E402
from ui import open_page  # noqa: E402

NO_ROOM = "not enough disk space on the computer: 8796.1 GB needed (8795.0 GB for the video"


@pytest.fixture()
def huge(tmp_path):
    """8.8 TB that take no space (a sparse file): more than any disk these tests run on has free."""
    p = tmp_path / "huge.mp4"
    p.touch()
    os.truncate(p, 8_795_000_000_000)
    return p


@pytest.fixture()
def small(tmp_path):
    p = tmp_path / "small.mp4"
    p.write_bytes(b"not really a video" * 100)
    return p


def scans(app):
    return {w["name"]: w["video"] for w in json.loads(app.get("/api/workspaces"))}


def new_scan(page):
    page.locator("#topScanName").click()
    page.locator(".sc-new").click()


def test_new_scan_refuses_a_video_that_does_not_fit_and_creates_nothing(page, app, huge, small):
    open_page(page, "scan")
    before = scans(app)
    new_scan(page)
    page.locator("#scNewName").fill("phone")
    page.locator("#scUpload").set_input_files(huge)
    expect(page.locator("#scErr")).to_contain_text(NO_ROOM)
    assert scans(app) == before
    page.locator("#scUpload").set_input_files(small)  # the same window, name and all, takes one that fits
    expect(page.locator("#topScanName")).to_have_text("phone")
    assert scans(app)["phone"].endswith("/phone/.ui/small.mp4")


def test_the_assisted_start_refuses_a_video_that_does_not_fit_and_creates_nothing(page, app, huge, small):
    open_page(page, "scan", EMPTY)
    before = scans(app)
    page.locator("#asName").fill("walk")
    page.locator("#asFile").set_input_files(huge)
    expect(page.locator("#asErr")).to_contain_text(NO_ROOM)
    assert scans(app) == before
    page.locator("#asFile").set_input_files(small)
    expect(page.locator("#topScanName")).to_have_text("walk")
    expect(page.get_by_text("What did you film?")).to_be_visible()
    assert scans(app)["walk"].endswith("/walk/.ui/small.mp4")


def test_replacing_with_a_video_that_does_not_fit_says_so_before_asking(page, app, huge, small):
    open_page(page, "scan", EMPTY)

    def choose(label, file):
        page.locator("#topScanName").click()
        page.locator(f'.sc-more[data-more="{EMPTY}"]').click()
        with page.expect_file_chooser() as chooser:
            page.get_by_role("menuitem", name=label).click()
        chooser.value.set_files(file)

    choose("Upload a video…", small)
    expect(page.locator("#toast")).to_be_hidden()
    expect(page.locator("#asUse")).to_be_visible()  # the page has read the scan again: it has a video
    choose("Replace the video…", huge)
    expect(page.locator("#toast")).to_contain_text(NO_ROOM)
    expect(page.locator("#repModal")).to_be_hidden()
    assert scans(app)[EMPTY].endswith("small.mp4")


@pytest.mark.console_error(r"status of 507")  # the browser logs the refusal this test makes
def test_an_upload_refused_after_all_leaves_no_empty_scan(page, app, small):
    """The disk filled between the question and the upload."""
    open_page(page, "scan")
    page.route("**/api/workspaces", lambda r: r.fulfill(status=507, json={"error": "not enough disk space: just now"})
               if r.request.method == "POST" else r.continue_())
    before = scans(app)
    new_scan(page)
    page.locator("#scUpload").set_input_files(small)
    expect(page.locator("#scErr")).to_have_text("not enough disk space: just now")
    assert scans(app) == before


@pytest.mark.console_error(r"status of 403")  # the refusal, as the browser logs it
def test_another_websites_page_cannot_create_a_scan(page, app):
    page.goto(app.url.replace("127.0.0.1", "localhost") + "/about")  # another site to the browser, open to 127.0.0.1's
    before = scans(app)
    with page.expect_response(app.url + "/api/workspaces") as answer:
        page.evaluate("(url) => fetch(url, { method: 'POST', mode: 'no-cors', body: '{\"name\": \"planted\"}' })", app.url + "/api/workspaces")
    assert answer.value.status == 403 and scans(app) == before
