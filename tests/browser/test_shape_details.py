"""Adding a detail to the clean model (#88): from an area the shapes left over or with the brush, said to be a basic shape, with its sizes measured
or typed; then a part like the others that can be left out, changed and removed. And marking with fingers, on a phone."""

import json
import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from scan_fixture import SCAN  # noqa: E402
from test_find_shapes import open_panel, painted, preview, shown  # noqa: E402
from test_navigation import camera  # noqa: E402


def marking(page):
    expect(page.locator("#shapesHome")).to_have_attribute("data-painted", "mark/", timeout=30_000)


def measured(page):
    expect(page.locator("#shBusy")).to_have_text("", timeout=30_000)
    return int(page.locator("#shapesHome").get_attribute("data-marked"))


def details(app):
    return json.loads(app.get(f"/api/workspaces/{SCAN}/shapes"))["details"]


def test_a_leftover_becomes_a_part_that_is_the_users(page, app, found):
    preview(page)
    open_panel(page)
    painted(page)
    page.locator("[data-sel=l0]").click()
    page.locator("[data-from=left]").click()
    marking(page)
    assert measured(page) > 50
    expect(page.locator("#shKinds")).to_contain_text("best match")
    expect(page.locator("#shSide")).to_contain_text("Adds")
    expect(page.locator("#shSide input, #shSide select, #shSide button")).to_have_count(0)  # a fact, not a choice
    expect(page.locator("#shapesHome")).to_have_attribute("data-ghosts", "new")
    page.locator("[data-kind=circle]").click()
    measured(page)
    expect(page.locator("[data-kind=circle]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#shSizes input")).to_have_count(2)
    page.locator("[data-size=height]").fill("7,5")
    page.locator("[data-mark=keep]").click()  # at once: with the size just typed
    mine = page.locator(".sh-part", has=page.locator(".sh-yours"))
    expect(mine).to_contain_text("Round peg")
    expect(mine).to_contain_text("stands out 7.5 u (typed)")
    expect(mine).to_contain_text(re.compile(r"diameter [\d.]+ u ± "))
    expect(mine.locator("input")).to_be_checked()
    expect(page.locator("#shapesHome")).to_have_attribute("data-ghosts", re.compile("u1"))
    page.locator("#shBuild").click()
    shown(page, "solid")
    expect(page.locator("#shChanged")).to_have_count(0)

    page.reload()  # kept with the scan
    page.locator("#tabPreview").click()
    open_panel(page)
    page.locator("[data-tab=model]").click()
    mine.locator(".sh-item").click()
    mine.locator("[data-edit=u1]").click()
    marking(page)
    assert measured(page) > 50
    expect(page.locator("[data-size=height]")).to_have_value("7.5")
    expect(page.locator("#shSizes")).to_contain_text("typed, measured")
    page.locator("[data-size=height]").fill("")
    page.locator("[data-size=height]").press("Tab")
    expect(page.locator("#shSizes")).not_to_contain_text("typed, measured")
    measured(page)
    page.locator("[data-mark=keep]").click()
    expect(mine).not_to_contain_text("typed")
    expect(page.locator("#shChanged")).to_be_visible()  # the model on show has the earlier one
    mine.locator("input").uncheck()
    expect(mine).to_have_class(re.compile("out"))
    mine.locator(".sh-item").click()
    mine.locator("[data-ask=u1]").click()
    mine.locator("[data-do=keepit]").click()
    mine.locator("[data-ask=u1]").click()
    assert len(details(app)) == 1
    mine.locator("[data-remove=u1]").click()
    expect(mine).to_have_count(0)
    assert details(app) == []


def test_the_brush_marks_erases_and_undoes_and_beside_the_model_it_turns(page, app, found):
    preview(page)
    open_panel(page)
    page.locator("[data-tab=model]").click()
    page.locator("#shAdd").click()
    marking(page)
    expect(page.locator("[data-mark=keep]")).to_be_disabled()
    box = page.locator("#view canvas").first.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def drag(x0, x1):
        page.mouse.move(x0, y)
        page.mouse.down()
        page.mouse.move(x1, y, steps=5)
        page.wait_for_timeout(100)
        page.mouse.up()

    was = camera(page)
    drag(x - 20, x + 20)
    some = measured(page)
    assert some > 0 and camera(page) == was
    page.locator("[data-tool=take]").click()
    drag(x, x + 20)
    assert 0 < measured(page) < some
    page.locator("[data-mark=undo]").click()
    assert measured(page) == some
    drag(box["x"] + box["width"] - 30, box["x"] + box["width"] - 130)
    assert measured(page) == some and camera(page) != was
    page.locator("[data-mark=clear]").click()
    assert measured(page) == 0
    page.keyboard.press("Escape")  # one step back: out of the marking, not of the panel
    expect(page.locator("#shAdd")).to_be_visible()
    assert details(app) == []


def test_a_detail_is_still_listed_when_the_shapes_are_out_of_date(page, app, found):
    import os
    import time

    from motiongrammetry import shapemarks, shapes

    d = shapes.load(found)
    ground = shapemarks.ground(found, d)
    got = shapemarks.attempt(ground, d, {"from": {"left": 0}}, None)
    shapemarks.save(ground, d, {"faces": got["faces"], "kind": got["kind"]}, None)
    now = time.time_ns()
    os.utime(found.mesh / "mesh_clean.ply", ns=(now, now))
    preview(page)
    open_panel(page)
    page.locator("[data-tab=model]").click()
    expect(page.locator("#shParts")).to_contain_text("looked for again once the shapes are found")
    expect(page.locator("#shAdd")).to_have_count(0)


def test_a_detail_whose_area_is_gone_can_be_marked_again(page, app, found):
    from motiongrammetry import shapemarks, shapes

    d = shapes.load(found)
    ground = shapemarks.ground(found, d)
    got = shapemarks.attempt(ground, d, {"from": {"left": 0}}, None)
    shapemarks.save(ground, d, {"faces": got["faces"], "kind": got["kind"]}, None)
    p = found.root / "shapes" / "details.json"  # as after the cameras were placed again
    kept = json.loads(p.read_text())
    kept["list"][0].update(cameras="0", mesh={**kept["list"][0]["mesh"], "stamp": [0, 0]})
    p.write_text(json.dumps(kept))
    preview(page)
    open_panel(page)
    page.locator("[data-tab=model]").click()
    mine = page.locator(".sh-part", has=page.locator(".sh-yours"))
    expect(mine).to_contain_text("not in the model: the mesh changed")
    expect(mine.locator("input")).to_be_disabled()
    mine.locator(".sh-item").click()
    mine.locator("[data-edit=u1]").click()
    marking(page)
    expect(page.locator("#shapesHome")).to_contain_text("mark it again")
    page.locator("[data-mark=cancel]").click()
    expect(mine).to_have_count(1)  # not lost
