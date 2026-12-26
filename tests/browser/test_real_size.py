"""The scan's real size (#87): the size line in the Layers box, the Real size panel with its two clicks
on the model, measuring with it, the orientation tools beside it, the Export window's texts, and a phone."""

import json
import math
import os
import re
import time

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

import numpy as np  # noqa: E402
import trimesh  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from scan_fixture import SCAN  # noqa: E402
from test_navigation import camera, open_preview  # noqa: E402
from ui import click_on_view, drag_on_view, frames_drawn  # noqa: E402

LINE, MM = "#sizeBtn", r"[\d.]+ × [\d.]+ × [\d.]+ mm"


def saved(app):
    return json.loads(app.get(f"/api/workspaces/{SCAN}/state"))["scale"]


def picked(page, n):
    expect(page.locator("#view")).to_have_attribute("data-picked", str(n))


def pick(page, fx, fy, n):
    click_on_view(page, fx=fx, fy=fy)
    picked(page, n)


def pair(page):
    """Two points on the model, well apart (it is framed in the middle of the view)."""
    pick(page, 0.4, 0.5, 1)
    pick(page, 0.6, 0.5, 2)


def open_panel(page):
    page.locator(LINE).click()
    expect(page.locator("#sizePanel")).to_be_visible()


def set_size(page, length, unit="mm"):
    page.locator("#szLen").fill(str(length))
    page.locator("#szUnit").select_option(unit)
    page.locator("#szSet").click()
    expect(page.locator("#szMsg")).to_contain_text("saved")


def numbers(text):
    return [float(x) for x in re.findall(r"[\d.]+", text)]


def test_two_clicks_and_a_length_set_the_size_which_is_kept_changed_and_removed(page, app):
    open_preview(page)
    expect(page.locator(LINE)).to_have_text("No real size set")
    open_panel(page)
    expect(page.locator("#szSet")).to_be_disabled()
    page.locator("#szLen").fill("12")
    expect(page.locator("#szSet")).to_be_disabled()  # no points yet
    pair(page)
    expect(page.locator("#szLen")).to_have_value("")  # a new pair asks for its own length
    expect(page.locator("#szDist")).to_have_text("Two points picked")
    set_size(page, 12, "cm")
    s = saved(app)
    assert s["set"] and s["unit"] == "cm" and math.isclose(math.dist(*s["points"]) * s["mm_per_unit"], 120)
    expect(page.locator("#szDist")).to_have_text("120.0 mm (the length you set)")
    expect(page.locator(LINE)).to_have_text(re.compile(rf"^\s*{MM}$"))
    # the size shown is the model's
    size = trimesh.load(str(app.root / SCAN / "mesh/textured.ply"), force="mesh").extents * s["mm_per_unit"]
    assert sorted(numbers(page.locator(LINE).inner_text())) == pytest.approx(sorted(size), rel=0.02)

    page.reload()
    expect(page.locator("#loading")).to_be_hidden(timeout=30_000)
    expect(page.locator(LINE)).to_have_text(re.compile(rf"^\s*{MM}$"))
    before = numbers(page.locator(LINE).inner_text())
    open_panel(page)
    picked(page, 2)  # the points and the length that were set, to correct them
    expect(page.locator("#szLen")).to_have_value("12")
    expect(page.locator("#szUnit")).to_have_value("cm")
    expect(page.locator("#szSet")).to_be_disabled()
    set_size(page, 24, "cm")
    assert numbers(page.locator(LINE).inner_text()) == pytest.approx([2 * x for x in before], rel=0.02)
    set_size(page, 6, "m")  # from 1 m on, in metres
    expect(page.locator(LINE)).to_have_text(re.compile(r" m$"))

    page.locator("#szRemove").click()
    expect(page.locator(LINE)).to_have_text("No real size set")
    expect(page.locator("#szRemove")).to_be_hidden()
    assert not saved(app)["set"]


def test_once_set_two_clicks_measure_and_escape_steps_back(page, app):
    open_preview(page)
    open_panel(page)
    pair(page)
    set_size(page, 100)
    pick(page, 0.45, 0.5, 1)  # a third click starts a new pair
    expect(page.locator("#szHelp")).to_contain_text("second point")
    pick(page, 0.55, 0.5, 2)
    expect(page.locator("#szDist")).to_have_text(re.compile(r"^[\d.]+ mm$"))
    assert 20 < numbers(page.locator("#szDist").inner_text())[0] < 95
    expect(page.locator("#szSet")).to_be_disabled()  # measuring changes nothing
    a = camera(page)
    drag_on_view(page)  # a drag turns the model: no point
    assert camera(page)["pos"] != a["pos"]
    picked(page, 2)
    click_on_view(page, fx=0.97, fy=0.6)
    expect(page.locator("#szMsg")).to_contain_text("missed the model")
    page.keyboard.press("Escape")  # back to the pair that was set
    expect(page.locator("#szDist")).to_have_text("100.0 mm (the length you set)")
    page.keyboard.press("Escape")
    expect(page.locator("#sizePanel")).to_be_hidden()
    expect(page.locator("#pvSide")).to_be_hidden()
    click_on_view(page)
    expect(page.locator("#view")).not_to_have_attribute("data-picked", re.compile("."))
    assert math.isclose(saved(app)["length"], 100)


def test_a_short_pair_is_warned_about(page):
    open_preview(page)
    open_panel(page)
    pick(page, 0.5, 0.5, 1)
    pick(page, 0.51, 0.5, 2)
    expect(page.locator("#szWarn")).to_contain_text("short for this model")
    pair(page)
    expect(page.locator("#szWarn")).to_be_empty()


def test_the_layers_box_keeps_its_width_with_every_size_text(page):
    open_preview(page)
    box = lambda: page.locator("#layers").evaluate("(b) => [b.getBoundingClientRect().width, b.scrollWidth <= b.clientWidth]")  # noqa: E731
    assert box() == [220, True]
    open_panel(page)
    pair(page)
    for length, unit in ((900, "mm"), (12345, "m")):
        set_size(page, length, unit)
        assert box() == [220, True]


def test_one_panel_at_a_time_and_an_unsaved_orientation_is_never_dropped(page):
    open_preview(page)
    size, orient = page.locator("#sizePanel"), page.locator("#orientPanel")
    open_panel(page)
    page.locator("#orientBtn").click()
    expect(orient).to_be_visible()
    expect(size).to_be_hidden()
    open_panel(page)  # nothing turned: the orientation tools make way
    expect(orient).to_be_hidden()
    page.locator("#orientBtn").click()
    page.locator("[data-turn='x,1']").click()
    expect(page.locator("#orState")).to_have_text("· not saved")
    page.locator(LINE).click()
    expect(size).to_be_hidden()
    expect(page.locator("#orMsg")).to_contain_text("save or cancel this first")
    expect(page.locator("#orState")).to_have_text("· not saved")
    page.locator("#orSave").click()
    expect(orient).to_be_hidden()
    open_panel(page)
    pair(page)


def test_turning_the_model_swaps_the_sides_shown(page, app):
    clean = app.root / SCAN / "mesh/mesh_clean.ply"  # the test scan is a cube: one with three sides
    m, at = trimesh.load(str(clean), process=False), clean.stat()
    m.apply_transform(np.diag([1, 0.7, 0.4, 1]))
    m.export(str(clean))
    os.utime(clean, ns=(at.st_atime_ns, at.st_mtime_ns))
    open_preview(page)
    page.locator("#layers input[data-layer=clean]").check()
    page.locator("#layers input[data-layer=textured]").uncheck()
    expect(page.locator("#loading")).to_be_hidden()
    open_panel(page)
    pair(page)
    set_size(page, 100)
    w, h, d = numbers(page.locator(LINE).inner_text())
    page.locator("#orientBtn").click()
    page.locator("[data-turn='x,1']").click()
    page.locator("#orSave").click()
    expect(page.locator("#orientPanel")).to_be_hidden()
    frames_drawn(page)
    assert numbers(page.locator(LINE).inner_text()) == pytest.approx([w, d, h], abs=1.1)
    assert len({round(x, -1) for x in (w, h, d)}) == 3


def test_rerun_cameras_outdate_it_and_an_older_model_cannot_set_it(page, app):
    open_preview(page)
    open_panel(page)
    pair(page)
    set_size(page, 100)
    t = time.time_ns() + 10 * 10**9
    ws = app.root / SCAN
    os.utime(ws / "colmap/sparse/0/images.bin", ns=(t, t))
    os.utime(ws / ".stamps/sfm", ns=(t, t))
    page.reload()
    expect(page.locator("#loading")).to_be_hidden(timeout=30_000)
    expect(page.locator(LINE)).to_have_text("Real size outdated: set it again")
    open_panel(page)
    picked(page, 0)  # its points mean nothing now; the length is offered again
    expect(page.locator("#szLen")).to_have_value("100")
    expect(page.locator("#szHelp")).to_contain_text("no longer applies")
    click_on_view(page)  # the meshes are still the ones made before
    expect(page.locator("#szMsg")).to_contain_text("made before the cameras were re-run")
    picked(page, 0)


def test_the_export_window_says_which_size_it_uses(page, app):
    open_preview(page)
    page.locator("#topExport").click()
    text = page.locator("#exHeightHelp")
    expect(text).to_contain_text("no scale of its own")
    page.locator("#exSize").click()  # to the panel
    expect(page.locator("#exportModal")).to_be_hidden()
    expect(page.locator("#sizePanel")).to_be_visible()
    pair(page)
    set_size(page, 100)
    page.locator("#topExport").click()
    expect(text).to_contain_text("at the real size you set")
    expect(page.locator("#exHeight")).to_have_attribute("placeholder", "real size")
    page.locator("#exHeight").fill("50")
    expect(text).to_contain_text("This height replaces the real size")
    page.locator("#exRealSize").click()
    expect(page.locator("#exHeight")).to_have_value("")
    expect(text).to_contain_text("at the real size you set")
    page.locator("#exBuild").click()
    expect(page.locator("#exStatus")).to_contain_text("real size", timeout=60_000)


def test_the_link_from_another_page_opens_the_panel(page):
    page.goto(f"/?open=size#{SCAN}")
    expect(page.locator("#sizePanel")).to_be_visible(timeout=30_000)
