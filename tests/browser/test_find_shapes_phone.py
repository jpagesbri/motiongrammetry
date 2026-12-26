"""Find shapes on a phone (#88): from the 3D panel, with taps."""

import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from test_phone import browser_context_args, fits, size  # noqa: E402,F401
from test_phone import progress  # noqa: E402
from test_phone_touch import middle  # noqa: E402
from test_find_shapes import painted, shown  # noqa: E402


def open_panel(page):
    progress(page, tab="3d")
    expect(page.locator("#mpLayers [aria-pressed=true]")).to_have_text("Plain")
    expect(page.locator("#loading")).to_be_hidden(timeout=30_000)
    page.locator("#mpGrab").tap()
    page.locator("#mpShapes").tap()
    expect(page.locator("#shapesPanel")).to_be_visible()
    expect(page.locator("#mpPanel")).to_be_hidden()


def test_shapes_and_their_leftovers_with_taps(page, found):
    open_panel(page)
    painted(page)
    fits(page, "the list")
    x, y = middle(page, "#view canvas")
    page.touchscreen.tap(x, y)
    painted(page, "[sl]\\d+")
    page.locator("[data-sel=l0]").tap()
    painted(page, "l0")
    expect(page.locator("#shPhoto polygon")).to_have_count(1)
    fits(page, "a leftover")
    page.locator("#mpShClose").tap()
    expect(page.locator("#shapesPanel")).to_be_hidden()
    expect(page.locator("#mpPanel")).to_be_visible()


def test_the_search_starts_and_stops_with_taps(page, not_yet):
    open_panel(page)
    fits(page, "before")
    page.locator("#shFind").tap()
    expect(page.locator("[data-do=stop]")).to_be_visible()
    fits(page, "looking")
    page.locator("[data-do=stop]").tap()
    expect(page.locator("#shFind")).to_have_text(re.compile("Find shapes"))


def test_a_model_is_built_and_looked_at_with_taps(page, found):
    open_panel(page)
    painted(page)
    page.locator("[data-tab=model]").tap()
    fits(page, "the parts")
    page.locator("#shBuild").tap()
    shown(page, "solid")
    fits(page, "the model")
    page.locator("[data-show=far]").tap()
    shown(page, "deviation")
    page.locator("[data-sel=a0]").tap()
    expect(page.locator("#shPhoto polygon")).to_have_count(1)
    fits(page, "an area that is not in it")
