"""Find shapes (#88): the Preview's panel, from the search to the measurements, the colours on the model, the leftovers with
their photos, the real size changing only the numbers, results that no longer apply, and a scan shapes don't suit."""

import json
import os
import re
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from motiongrammetry import shapes  # noqa: E402
from scan_fixture import SCAN  # noqa: E402
from test_navigation import camera  # noqa: E402
from ui import click_on_view, frames_drawn, open_page  # noqa: E402


def preview(page):
    open_page(page, "scan")
    page.locator("#tabPreview").click()
    expect(page.locator("#loading")).to_be_hidden(timeout=30_000)
    frames_drawn(page)


def open_panel(page):
    page.locator("#shapesBtn").click()
    expect(page.locator("#shapesPanel")).to_be_visible()


def painted(page, selected=""):
    expect(page.locator("#shapesHome")).to_have_attribute("data-painted", re.compile(rf"^\d+/{selected}$"))


def test_finding_shapes_lists_them_with_their_measurements_and_colours_the_model(page, app, not_yet):
    preview(page)
    open_panel(page)
    expect(page.locator("#shBody")).to_contain_text("flat faces, cylinders and spheres")
    page.locator("#shFind").click()
    expect(page.locator(".sh-bar")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#shapesPanel")).to_be_hidden()  # it goes on
    open_panel(page)
    expect(page.locator("#shList [data-sel=s0]")).to_contain_text("Cylinder", timeout=60_000)
    painted(page)
    row = page.locator("[data-sel=s0]").inner_text()
    assert re.search(r"⌀ [\d.]+ u ± [\d.]+ u", row) and "fit error" in row and "of the surface" in row
    expect(page.locator("#shUnits")).to_contain_text("No real size set")
    shares = [float(x) for x in re.findall(r"([\d.]+)%", " ".join(page.locator("#shCover dd").all_inner_texts()))]
    assert len(shares) == 3 and abs(sum(shares) - 100) < 0.3
    expect(page.locator("#shRel")).to_contain_text("apart")  # its two ends
    before = json.loads(app.get(f"/api/workspaces/{SCAN}/shapes"))["result"]["labels"]
    page.reload()  # kept with the scan
    page.locator("#tabPreview").click()
    open_panel(page)
    painted(page)
    assert json.loads(app.get(f"/api/workspaces/{SCAN}/shapes"))["result"]["labels"] == before


def test_a_search_can_be_stopped(page, app, not_yet):
    preview(page)
    open_panel(page)
    page.locator("#shFind").click()
    page.locator("[data-do=stop]").click()
    expect(page.locator("#shFind")).to_be_visible()
    expect(page.locator("#shFind")).to_have_text("Find shapes")
    assert json.loads(app.get(f"/api/workspaces/{SCAN}/shapes"))["result"] is None


def test_a_leftover_is_shown_on_the_model_and_in_the_photos_that_see_it(page, found):
    preview(page)
    open_panel(page)
    painted(page)
    was = camera(page)
    page.locator("[data-sel=l0]").click()
    painted(page, "l0")
    expect(page.locator("[data-sel=l0]")).to_have_attribute("aria-pressed", "true")
    assert camera(page) != was  # turned to face it
    expect(page.locator("#shPhoto polygon")).to_have_count(1)
    expect(page.locator("#shPhotoN")).to_have_text(re.compile(r"photo 1 of [2-8]"))
    close, name = page.locator("#shPhoto svg").get_attribute("viewBox"), page.locator(".sh-name").inner_text()
    page.locator("[data-do=whole]").click()
    expect(page.locator("#shPhoto svg")).not_to_have_attribute("viewBox", close)
    page.locator("[data-do=next]").click()
    expect(page.locator(".sh-name")).not_to_have_text(name)
    page.locator("[data-do=prev]").click()
    expect(page.locator(".sh-name")).to_have_text(name)
    page.locator("[data-do=open]").click()
    expect(page.locator("#pvFrames")).to_be_visible()
    expect(page.locator("#fvPos")).to_contain_text(str(int(name[1:3]) + 1))
    page.get_by_role("tab", name="3D model").click()
    page.keyboard.press("Escape")  # one step back: the selection, then the panel
    painted(page)
    page.keyboard.press("Escape")
    expect(page.locator("#shapesPanel")).to_be_hidden()


def test_a_click_on_the_model_selects_what_is_there(page, found):
    preview(page)
    open_panel(page)
    painted(page)
    click_on_view(page, fx=0.5, fy=0.5)
    painted(page, "[sl]\\d+")
    key = page.locator("#shapesHome").get_attribute("data-painted").split("/")[1]
    expect(page.locator(f"[data-sel={key}]")).to_have_attribute("aria-pressed", "true")
    page.locator("#shColours").uncheck()
    frames_drawn(page)
    click_on_view(page, fx=0.02, fy=0.98)
    painted(page, key)  # nothing to click on while the colours are off


def test_the_real_size_changes_the_numbers_and_needs_no_new_search(page, app, found):
    preview(page)
    open_panel(page)
    painted(page)
    kept = (found.root / "shapes" / "shapes.json").read_bytes()
    page.locator("[data-do=size]").click()
    expect(page.locator("#sizePanel")).to_be_visible()
    expect(page.locator("#shapesPanel")).to_be_hidden()  # one panel at a time
    state = json.loads(app.get(f"/api/workspaces/{SCAN}/state"))["scale"]
    body = {"points": [[0, 0, 0], [0, 0, 1]], "length": 45, "unit": "mm", "cameras": state["cameras"]}
    page.evaluate("([s, b]) => fetch(`/api/workspaces/${s}/scale`, { method: 'POST', body: JSON.stringify(b) })", [SCAN, body])
    open_panel(page)
    expect(page.locator("#sizePanel")).to_be_hidden()
    expect(page.locator("#shUnits")).to_contain_text("not with a caliper")
    d = float(re.search(r"⌀ ([\d.]+) mm", page.locator("[data-sel=s0]").inner_text()).group(1))
    assert abs(d - 40) < 1
    expect(page.locator("#shBody")).not_to_contain_text("Out of date")
    assert (found.root / "shapes" / "shapes.json").read_bytes() == kept


def test_shapes_of_an_earlier_mesh_say_so_and_are_not_drawn(page, found):
    now = time.time_ns()
    os.utime(found.mesh / "mesh_clean.ply", ns=(now, now))
    preview(page)
    open_panel(page)
    expect(page.locator("#shBody")).to_contain_text("Out of date: the clean mesh changed since")
    expect(page.locator("[data-sel=s0]")).to_be_visible()  # the earlier numbers stay readable
    expect(page.locator("#shapesHome")).not_to_have_attribute("data-painted", re.compile("."))
    expect(page.locator("#shFind")).to_have_text("Find again")


def test_a_scan_shapes_dont_suit_says_so_instead_of_listing_any(page, found):
    p = found.root / "shapes" / "shapes.json"
    d = {**json.loads(p.read_text()), "suits": False, "shapes": [], "relations": [], "leftovers": [], "bits": 0}
    p.write_text(json.dumps(d))
    preview(page)
    open_panel(page)
    expect(page.locator("#shUnsuited")).to_contain_text("don't suit this scan")
    expect(page.locator(".sh-item")).to_have_count(0)


def test_it_shares_the_side_column_with_the_orientation_tools(page, found):
    preview(page)
    open_panel(page)
    page.locator("#orientBtn").click()
    expect(page.locator("#orientPanel")).to_be_visible()
    expect(page.locator("#shapesPanel")).to_be_hidden()
    open_panel(page)
    expect(page.locator("#orientPanel")).to_be_hidden()
    page.goto(f"/?open=shapes#{SCAN}")
    expect(page.locator("#shapesPanel")).to_be_visible()


def test_a_scan_without_a_mesh_has_no_button_and_lengths_read_as_in_the_command(page, app):
    open_page(page, "scan", "blank")
    page.locator("#tabPreview").click()
    expect(page.locator("#shapesBtn")).to_be_hidden()
    cases = [(1.23456, 2, None, 0.03), (1.23456, 2, None, 0.003), (0.5, 2, 100, 0.0012), (30, 40, 100, 0.02), (0.01234, 2, 100, None), (0.5, 2, 100, 0.3)]
    said = page.evaluate("async (c) => { const { lengthText } = await import('/shapes.js'); return c.map((a) => lengthText(...a)); }", cases)
    assert said == [shapes.length_text(*c) for c in cases]
    assert Path(app.root / "blank").exists()


# ---- the model made of them ---------------------------------------------------------------------------
def shown(page, what, selected=""):
    expect(page.locator("#shapesHome")).to_have_attribute("data-painted", f"{what}/{selected}", timeout=60_000)


def model_of(app):
    return json.loads(app.get(f"/api/workspaces/{SCAN}/shapes"))["model"]


def test_a_model_is_proposed_built_looked_at_and_taken_out(page, app, found):
    preview(page)
    open_panel(page)
    painted(page)
    page.locator("[data-tab=model]").click()
    expect(page.locator("#shapesPanel")).to_contain_text("anything uncertain is left out")
    expect(page.locator("[data-part=p1]")).to_be_checked()
    expect(page.locator(".sh-part").first).to_contain_text("Adds")
    expect(page.locator("#shParts select")).to_have_count(0)  # whether it adds or cuts is not a choice
    unsure = page.locator(".sh-part.out")
    expect(unsure.first).to_contain_text("Proposed as left out:")
    expect(unsure.first.locator("input")).not_to_be_checked()
    mesh = (found.mesh / "mesh_clean.ply").read_bytes()
    page.locator("#shBuild").click()
    shown(page, "solid")
    expect(page.locator("#shBuild")).to_have_text("Build again")
    expect(page.locator("#shFar")).to_contain_text("The scan is typically")
    assert (found.mesh / "mesh_clean.ply").read_bytes() == mesh
    click_on_view(page, fx=0.5, fy=0.5)
    shown(page, "solid", "pp1")
    page.locator("[data-show=far]").click()
    shown(page, "deviation")
    click_on_view(page, fx=0.5, fy=0.5)
    expect(page.locator("#shMsg")).to_have_text(re.compile(r"Here the scan is [\d.]+ u (in|out)side the model"))
    page.locator("[data-sel=a0]").click()
    expect(page.locator("#shPhoto polygon")).to_have_count(1)
    with page.expect_download() as d:
        page.locator("[data-do=stl]").click()
    assert d.value.suggested_filename.endswith(".stl") and Path(d.value.path()).stat().st_size > 10_000
    expect(page.locator("#shMsg")).to_contain_text("Saved")
    page.locator("[data-tab=shapes]").click()  # what is left over can still be chosen
    painted(page)
    page.locator("[data-sel=l0]").click()
    painted(page, "l0")


def test_a_part_chosen_is_previewed_and_brought_into_view(page, found):
    preview(page)
    open_panel(page)
    painted(page)
    page.locator("[data-tab=model]").click()
    home = page.locator("#shapesHome")
    expect(home).to_have_attribute("data-ghosts", "")
    out = page.locator(".sh-part.out")
    name = out.locator("input").first.get_attribute("data-part")
    view = page.locator("#view canvas").first
    before = view.screenshot()
    out.first.locator(".sh-item").click()  # one that is left out can be seen too, before there is a model
    expect(home).to_have_attribute("data-ghosts", name)
    assert view.screenshot() != before
    out.first.locator(".sh-item").click()
    expect(home).to_have_attribute("data-ghosts", "")
    page.locator("#shBuild").click()
    shown(page, "solid")
    page.locator(f"[data-part={name}]").check()  # ticked: shown until the model has it
    expect(home).to_have_attribute("data-ghosts", name)
    page.locator("[data-sel=pp1]").click()
    expect(home).to_have_attribute("data-ghosts", re.compile(rf"p1 {name}|{name} p1"))
    page.locator(f"[data-part={name}]").uncheck()
    expect(home).to_have_attribute("data-ghosts", "")


def test_the_choices_are_the_users_and_are_kept_with_the_model(page, app, found):
    preview(page)
    open_panel(page)
    page.locator("[data-tab=model]").click()
    page.locator("#shBuild").click()
    shown(page, "solid")
    was = model_of(app)
    part = page.locator(".sh-part.out input").first
    name = part.get_attribute("data-part")
    page.locator(f"[data-part={name}]").check()
    expect(page.locator("#shChanged")).to_be_visible()  # the one on show is the one before
    page.locator("#shBuild").click()
    for _ in range(300):
        now = model_of(app)
        if now["folder"] != was["folder"]:
            break
        page.wait_for_timeout(200)
    expect(page.locator("#shShow")).to_be_visible()
    expect(page.locator("#shChanged")).to_have_count(0)
    assert now["folder"] != was["folder"] and next(p for p in now["parts"] if p["id"] == name)["use"]
    page.reload()
    page.locator("#tabPreview").click()
    open_panel(page)
    page.locator("[data-tab=model]").click()
    expect(page.locator(f"[data-part={name}]")).to_be_checked()
    expect(page.locator("#shChanged")).to_have_count(0)
    page.locator("#shTidy").uncheck()
    expect(page.locator("#shChanged")).to_be_visible()
    expect(page.locator("#shTidied")).to_have_count(0)
    for s in page.locator("#shParts input").all():
        s.uncheck()
    expect(page.locator("#shBuild")).to_be_disabled()


def test_a_model_of_an_earlier_mesh_says_so_and_is_not_drawn(page, found):
    from motiongrammetry import shapemodel

    shapemodel.make(found)
    now = time.time_ns()
    os.utime(found.mesh / "mesh_clean.ply", ns=(now, now))
    preview(page)
    open_panel(page)
    page.locator("[data-tab=model]").click()
    expect(page.locator("#shBody")).to_contain_text("Out of date")
    expect(page.locator("[data-show=parts]")).to_be_disabled()
    expect(page.locator("[data-do=stl]")).to_have_count(0)
    expect(page.locator("#shBuild")).to_be_disabled()
    expect(page.locator("#shapesHome")).not_to_have_attribute("data-painted", re.compile("."))
