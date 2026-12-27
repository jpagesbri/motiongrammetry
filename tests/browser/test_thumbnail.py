"""Choosing a scan's thumbnail: a frame over the live 3D view, whose inside becomes the picture; it stays
until Automatic, and the view goes on moving as always under the frame."""

import io
import json

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from scan_fixture import SCAN  # noqa: E402
from test_navigation import camera, drag, moved, open_preview, zoom_in  # noqa: E402
from ui import frames_drawn, open_page  # noqa: E402

BACKGROUND = np.array([15, 17, 21])  # the 3D view's


def choose(page):
    page.locator("#topScan").click()
    page.locator(f'#scanPanel [data-more="{SCAN}"]').click()
    page.get_by_role("menuitem", name="Choose the thumbnail…").click()
    expect(page.locator("#thFrame")).to_be_visible()
    frames_drawn(page)


def save(page):
    page.locator("#thSave").click()
    expect(page.locator("#thFrame")).to_be_hidden()


def picture(app):
    return np.asarray(Image.open(io.BytesIO(app.get(f"/api/workspaces/{SCAN}/preview.jpg"))).convert("RGB")).astype(int)


def model_in(img):
    """Where the model is: a mask of what is not background."""
    return np.abs(img - BACKGROUND).max(axis=2) > 24


def own(app):
    return next(w for w in json.loads(app.get("/api/workspaces")) if w["name"] == SCAN)["preview_own"]


def in_frame(page):
    """What the screen shows inside the frame, at the picture's size."""
    box = page.locator("#thFrame").bounding_box()
    page.evaluate("document.querySelector('#thFrame').style.visibility = 'hidden'")
    shot = page.screenshot(clip=box)
    page.evaluate("document.querySelector('#thFrame').style.visibility = ''")
    return np.asarray(Image.open(io.BytesIO(shot)).convert("RGB").resize((640, 480))).astype(int)


def test_what_is_in_the_frame_becomes_the_thumbnail(page, app):
    open_preview(page)
    choose(page)
    box, view = page.locator("#thFrame").bounding_box(), page.locator("#view").bounding_box()
    assert box["width"] / box["height"] == pytest.approx(4 / 3, abs=0.01)
    assert view["x"] <= box["x"] and box["x"] + box["width"] <= view["x"] + view["width"]
    before = camera(page)
    drag(page)                         # turn
    drag(page, button="middle", dx=0.03)  # position
    zoom_in(page, steps=2)
    after = camera(page)
    assert moved(before["pos"], after["pos"]) and moved(before["target"], after["target"]) and after["dist"] < before["dist"]
    screen = in_frame(page)
    save(page)
    img = picture(app)
    assert img.shape == (480, 640, 3) and own(app)
    a, b = model_in(screen), model_in(img)
    assert 0.02 < b.mean() < 0.98
    assert (a & b).sum() / (a | b).sum() > 0.97  # the same place, the same size
    assert np.abs(screen - img).mean() < 6
    assert not moved(camera(page)["pos"], after["pos"])  # the view stays as it was left


def test_it_stays_until_automatic_and_cancel_changes_nothing(page, app):
    open_preview(page)
    choose(page)
    expect(page.locator("#thAuto")).to_be_hidden()  # nothing of yours to give up
    page.keyboard.press("Escape")
    expect(page.locator("#thFrame")).to_be_hidden()
    assert not own(app)
    choose(page)
    save(page)
    mine = picture(app)
    choose(page)
    zoom_in(page, steps=3)
    page.locator("#thCancel").click()
    expect(page.locator("#thFrame")).to_be_hidden()
    assert (picture(app) == mine).all()
    choose(page)
    page.locator("#thAuto").click()
    expect(page.locator("#thFrame")).to_be_hidden()
    assert not own(app)


def test_the_frame_goes_with_the_view_and_opens_from_run(page, app):
    open_page(page, "scan")  # on Run: the choice brings the 3D view
    choose(page)
    expect(page.locator("#panePreview")).to_be_visible()
    page.locator("#sizeBtn").click()  # another tool takes its place
    expect(page.locator("#thFrame")).to_be_hidden()
    expect(page.locator("#sizePanel")).to_be_visible()
    choose(page)
    expect(page.locator("#sizePanel")).to_be_hidden()
    page.locator("#tabRun").click()
    page.locator("#tabPreview").click()
    expect(page.locator("#thFrame")).to_be_hidden()


@pytest.mark.console_error(r"status of 400")  # the refusal this test makes
def test_one_that_is_not_saved_says_so_and_can_be_tried_again(page, app):
    open_preview(page)
    choose(page)
    page.route("**/preview?own=1", lambda r: r.fulfill(status=400, content_type="application/json", body='{"error": "the disk is full"}'), times=1)
    page.locator("#thSave").click()
    expect(page.locator("#thSay")).to_have_text("not saved: the disk is full")
    assert not own(app)
    save(page)
    assert own(app)

