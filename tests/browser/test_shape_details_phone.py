"""Adding a detail to the clean model on a phone (#88): one finger marks, two move the view, and all of it with taps."""

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from test_find_shapes import painted  # noqa: E402
from test_find_shapes_phone import open_panel  # noqa: E402
from test_navigation import camera  # noqa: E402
from test_phone import browser_context_args, fits, size  # noqa: E402,F401
from test_phone_touch import middle  # noqa: E402
from test_shape_details import details, marking, measured  # noqa: E402
from ui import Fingers  # noqa: E402


def test_a_detail_is_marked_with_one_finger_and_kept_with_taps(page, app, found):
    open_panel(page)
    painted(page)
    page.locator("[data-tab=model]").tap()
    page.locator("#shAdd").tap()
    marking(page)
    fits(page, "nothing marked")
    x, y = middle(page, "#view canvas")
    fingers, was = Fingers(page), camera(page)
    fingers.gesture(((x - 15, y - 20), (x + 15, y + 20)))
    some = measured(page)
    assert some > 0 and camera(page) == was
    fingers.pinch(x, y, 60, 140)  # two fingers: closer, and nothing marked
    assert measured(page) == some and camera(page) != was
    page.locator("[data-mark=cancel]").tap()
    page.locator("[data-tab=shapes]").tap()
    page.locator("[data-sel=l0]").tap()
    page.locator("[data-from=left]").tap()
    marking(page)
    measured(page)
    fits(page, "a detail")
    page.locator("[data-mark=keep]").tap()
    expect(page.locator(".sh-yours")).to_have_count(1)
    fits(page, "in the parts")
    assert [x["id"] for x in details(app)] == ["u1"]
