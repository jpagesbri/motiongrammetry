"""Real sizes for the parts the app found (#88): typed in the Model tab, previewed with the end that stays, kept, built and put back. And a detail
given by hand where the scan is too weak, with all its sizes typed."""

import json
import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from scan_fixture import SCAN  # noqa: E402
from test_find_shapes import model_of, open_panel, painted, preview, shown  # noqa: E402
from test_mark_details import details, marking, measured  # noqa: E402


def on_model(page):
    preview(page)
    open_panel(page)
    painted(page)
    page.locator("[data-tab=model]").click()


def settled(page):
    expect(page.locator("#shBusy")).to_have_text("", timeout=30_000)


def test_real_sizes_are_typed_previewed_kept_built_and_put_back(page, app, found):
    on_model(page)
    page.locator("#shBuild").click()
    shown(page, "solid")
    row = page.locator(".sh-part", has=page.locator("[data-sel=pp1]"))
    page.locator("[data-sel=pp1]").click()
    row.locator("[data-sizes=p1]").click()
    settled(page)
    expect(page.locator("#shSizes input")).to_have_count(2)
    expect(page.locator("#shSizes")).to_contain_text(re.compile(r"measured [\d.]+ u ± "))
    keep = page.locator("[data-part-do=keep]")
    expect(keep).to_be_disabled()  # nothing is typed
    page.locator("[data-size=length]").fill("120")
    held = page.locator("[data-held=length]")
    expect(held).to_contain_text("stays (white ring)")
    expect(page.locator("#shapesHome")).to_have_attribute("data-ghosts", re.compile("p1"))
    held.locator("[data-other]").click()
    settled(page)
    expect(page.locator("[data-size=length]")).to_have_value("120")
    page.locator("[data-back=length]").click()  # one step back
    expect(held).to_have_count(0)
    expect(page.locator("[data-size=length]")).to_have_value("")
    page.locator("[data-size=diameter]").fill("nothing")
    page.locator("[data-size=diameter]").press("Tab")
    expect(page.locator("#shBody")).to_contain_text("A size is a number above 0")
    page.locator("[data-size=diameter]").fill("44,5")
    keep.click()  # at once: with the size just typed
    expect(row).to_contain_text("⌀ 44.5 u")
    expect(row).to_contain_text("diameter 44.5 u typed, measured")
    expect(page.locator("#shChanged")).to_be_visible()
    page.locator("#shBuild").click()
    expect(page.locator(".sh-bar")).to_be_visible()
    shown(page, "solid")
    expect(page.locator("#shChanged")).to_have_count(0)
    m = model_of(app)
    assert next(p for p in m["parts"] if p["id"] == "p1")["radius"] / m["size"] == pytest.approx(0.2225)

    page.reload()
    page.locator("#tabPreview").click()
    open_panel(page)
    page.locator("[data-tab=model]").click()
    expect(row).to_contain_text("typed, measured")
    page.locator("[data-sel=pp1]").click()
    row.get_by_role("button", name="As measured").click()
    expect(row).not_to_contain_text("typed")
    expect(page.locator("#shChanged")).to_be_visible()
    assert json.loads(app.get(f"/api/workspaces/{SCAN}/shapes"))["edits"] == []


def test_sizes_whose_part_is_not_found_again_are_listed_and_not_used(page, app, found):
    from motiongrammetry import shapeedit, shapemodel, shapes

    d = shapes.load(found)
    shapeedit.save(found, d, shapemodel.choose(d), {"id": "p1", "typed": {"diameter": {"value": 44, "unit": "u"}}}, None)
    p = found.root / "shapes" / "edits.json"
    kept = json.loads(p.read_text())
    kept["list"][0].update(digest="another search", cameras="0")
    p.write_text(json.dumps(kept))
    on_model(page)
    lost = page.locator("[data-lost=e1]")
    expect(lost).to_contain_text("not used: the cameras were placed again")
    expect(page.locator("[data-sel=pp1]")).not_to_contain_text("typed")
    lost.locator("[data-remove=e1]").click()
    expect(lost).to_have_count(0)


def test_a_detail_the_scan_does_not_show_is_given_by_all_its_sizes(page, app, found):
    on_model(page)
    page.locator("#shAdd").click()
    marking(page)
    expect(page.locator("[data-mark=hand]")).to_have_count(0)  # not before something is marked, and never as one of the shapes
    box = page.locator("#view canvas").first.bounding_box()
    page.locator("#shWide").fill("0.04")
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.4)
    assert measured(page) > 0
    expect(page.locator("#shNoFit, #shKinds [aria-pressed=true]").first).to_be_visible()  # what the scan says of it is still there
    page.locator("[data-mark=hand]").click()
    settled(page)
    expect(page.locator("#shHand")).to_contain_text("Not measured from the scan")
    page.locator("#shHandKinds [data-kind=slot]").click()
    settled(page)
    expect(page.locator("#shSizes input")).to_have_count(3)
    keep = page.locator("[data-mark=keep]")
    page.locator("[data-size=length]").fill("12")
    page.locator("[data-size=width]").fill("6")
    settled(page)
    expect(page.locator("#shAcross")).to_contain_text("Type all of them")
    expect(keep).to_be_disabled()
    page.locator("[data-size=height]").fill("5")
    settled(page)
    if page.locator("#shWhich").count():  # flush: only then it is asked
        page.locator("[data-side=subtract]").click()
        settled(page)
    expect(page.locator("#shapesHome")).to_have_attribute("data-ghosts", "new")
    keep.click()
    mine = page.locator(".sh-part", has=page.locator(".sh-yours"))
    expect(mine).to_contain_text("typed, not measured from the scan")
    expect(mine).to_contain_text("length 12 u (typed), width 6 u (typed)")
    assert details(app)[0]["by_hand"]
    expect(mine.locator("[data-edit=u1]")).to_be_visible()
