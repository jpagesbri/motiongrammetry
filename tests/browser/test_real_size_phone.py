"""Setting the scan's real size on a phone (#87): from the 3D panel, with taps."""

import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from test_phone import browser_context_args, fits, size  # noqa: E402,F401
from test_phone_touch import in_3d, middle  # noqa: E402
from test_real_size import picked, saved  # noqa: E402


def test_the_real_size_is_set_with_taps(page, app):
    f = in_3d(page)
    page.locator("#mpGrab").tap()
    expect(page.locator("#mpSizeText")).to_have_text("No real size set")
    fits(page, "the panel")
    page.locator("#mpSize").tap()
    expect(page.locator("#sizePanel")).to_be_visible()
    expect(page.locator("#mpPanel")).to_be_hidden()
    expect(page.locator("#szHelp")).to_contain_text("Tap two points")
    x, y = middle(page, "#view canvas")
    f.pinch(x, y, 60, 80)  # not a point
    picked(page, 0)
    page.touchscreen.tap(x - 40, y)
    picked(page, 1)
    page.touchscreen.tap(x + 40, y)
    picked(page, 2)
    fits(page, "real size")
    page.locator("#szLen").fill("80")
    page.locator("#szSet").tap()
    expect(page.locator("#szMsg")).to_contain_text("saved")
    assert saved(app)["length"] == 80
    page.locator("#mpSzClose").tap()
    expect(page.locator("#sizePanel")).to_be_hidden()
    page.locator("#mpGrab").tap()
    expect(page.locator("#mpSizeText")).to_have_text(re.compile(r" mm$"))
    page.locator("#mpUp").tap()  # the other tool still opens, under its own name
    expect(page.locator("#mpOrHead")).to_be_visible()
    expect(page.locator("#mpSzHead")).to_be_hidden()
