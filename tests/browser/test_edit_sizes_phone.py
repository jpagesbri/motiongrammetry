"""Real sizes and details by hand on a phone (#88): with taps, and the button that keeps them always in reach."""

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from test_edit_sizes import settled  # noqa: E402
from test_find_shapes import painted  # noqa: E402
from test_find_shapes_phone import open_panel  # noqa: E402
from test_mark_details import marking, measured  # noqa: E402
from test_phone import browser_context_args, fits, size  # noqa: E402,F401
from test_phone_touch import middle  # noqa: E402
from ui import Fingers  # noqa: E402


def in_reach(page, button):
    """It is on the screen wherever the panel is scrolled to."""
    for top in (0, 10_000):
        page.evaluate("(y) => { document.querySelector('.pvside').scrollTop = y; }", top)
        expect(page.locator(button)).to_be_in_viewport(ratio=1)


def test_sizes_are_typed_and_a_detail_given_with_taps(page, found):
    open_panel(page)
    painted(page)
    page.locator("[data-tab=model]").tap()
    in_reach(page, "#shBuild")
    page.locator("[data-sel=pp1]").tap()
    page.locator("[data-sizes=p1]").tap()
    settled(page)
    page.locator("[data-size=length]").fill("120")
    settled(page)
    expect(page.locator("[data-held=length]")).to_be_visible()
    fits(page, "the sizes of a part")
    in_reach(page, "[data-part-do=keep]")
    page.locator("[data-part-do=keep]").tap()
    expect(page.locator("[data-sel=pp1]")).to_contain_text("typed")
    fits(page, "a typed part")

    page.locator("#shAdd").tap()
    marking(page)
    expect(page.locator("#shPage [data-page=what]")).to_be_disabled()
    in_reach(page, ".sh-stick [data-page=what]")
    x, y = middle(page, "#view canvas")
    Fingers(page).gesture(((x - 4, y - 4), (x + 4, y + 4)))
    some = measured(page)
    assert some > 0
    page.locator(".sh-stick [data-page=what]").tap()
    Fingers(page).gesture(((x - 30, y - 30), (x + 30, y + 30)))  # on the second page a finger turns the view
    assert measured(page) == some
    page.locator("[data-mark=hand]").tap()
    settled(page)
    page.locator("[data-size=diameter]").fill("6")
    page.locator("[data-size=height]").fill("5")
    settled(page)
    if page.locator("#shWhich").count():
        page.locator("[data-side=subtract]").tap()
        settled(page)
    fits(page, "a detail by hand")
    in_reach(page, "[data-mark=keep]")
    page.locator("[data-mark=keep]").tap()
    expect(page.locator(".sh-yours")).to_have_count(1)
