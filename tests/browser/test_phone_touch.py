"""The phone's 3D, Photos and camera path by touch (phoneviews.js, touch.js; #72), with real fingers on an
emulated phone, 360 and 412 px wide: turn, move and zoom, a tap on a camera, the panel of layers, swiping
and zooming photos, the path's map, the hints, and that the page itself stays put."""

import json
import math
import os
import re
import shutil
import time

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from motiongrammetry import checks  # noqa: E402
from motiongrammetry.workspace import Workspace  # noqa: E402
from scan_fixture import EMPTY, KEYFRAMES, SCAN  # noqa: E402
from test_phone import ALL, Job, browser_context_args, fits, menu, progress, size  # noqa: E402,F401
from ui import Fingers, frames_drawn  # noqa: E402

N = KEYFRAMES
# The 3D view's camera, its target, and how many model or point layers show
VIEW = """() => { const c = document.querySelector('#view canvas').navigation.controls, o = c.object, on = [];
  let top = o; while (top.parent) top = top.parent;
  top.traverse((x) => { if ((x.isMesh || x.isPoints) && !x.userData.overlay) { for (let p = x; p; p = p.parent) if (!p.visible) return; on.push(x.type); } });
  return { at: o.position.toArray(), to: c.target.toArray(), far: o.position.distanceTo(c.target), on }; }"""
# Where camera `i` is drawn on the screen
CAMERA = """async ([scan, i]) => { const s = await (await fetch(`/api/workspaces/${scan}/scene`)).json(), c = s.cameras[i], T = s.transform, d = s.extent * 0.035 * 0.7;
  const cv = document.querySelector('#view canvas'), o = cv.navigation.controls.object, r = cv.getBoundingClientRect();
  const p = [0, 1, 2].map((k) => c.center[k] + c.world_from_cam[k][2] * d), w = [0, 1, 2].map((k) => T[k][0] * p[0] + T[k][1] * p[1] + T[k][2] * p[2] + T[k][3]);
  o.updateMatrixWorld(); const v = new o.position.constructor(...w), far = v.distanceTo(o.position); v.project(o);
  return { x: r.left + (v.x + 1) / 2 * r.width, y: r.top + (1 - v.y) / 2 * r.height, far, name: c.name }; }"""
# The box in the photo on screen (the fixture's light rectangle): [left, top, right, bottom], or null
BOX = """() => { const cv = document.querySelector('#fvCanvas'), w = cv.width, h = cv.height, a = cv.getContext('2d').getImageData(0, 0, w, h).data;
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  for (let y = 0; y < h; y += 2) for (let x = 0; x < w; x += 2) if (a[4 * (y * w + x)] > 170 && a[4 * (y * w + x) + 2] < 160) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  return x1 < 0 ? null : [x0, y0, x1, y1]; }"""
STILL = "() => [scrollX, scrollY, document.scrollingElement.scrollTop, visualViewport.scale, visualViewport.offsetTop]"


def middle(page, selector):
    end = time.monotonic() + 10
    while not (b := page.locator(selector).first.bounding_box()):  # none when it is drawn again just then
        assert time.monotonic() < end, f"{selector} is not on the screen"
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def stays_put(page):
    assert page.evaluate(STILL) == [0, 0, 0, 1, 0]


def look(page):
    frames_drawn(page)
    return page.evaluate(VIEW)


def in_3d(page):
    progress(page, tab="3d")
    expect(page.locator("#mpLayers [aria-pressed=true]")).to_have_text("Colour")
    expect(page.locator("#loading")).to_be_hidden()
    return Fingers(page)


def in_photos(page):
    progress(page, tab="photos")
    expect(page.locator("#fvPos")).to_have_text(f"1 / {N}")
    page.wait_for_function(f"({BOX})()")
    return Fingers(page)


def from_further(page, f):
    """Step back, so the cameras around the model are on the screen."""
    f.pinch(*middle(page, "#view canvas"), 200, 80)
    look(page)


def cameras(page):
    """Where each camera is drawn, those clear of the buttons and the panel, nearest first."""
    all_ = [page.evaluate(CAMERA, [SCAN, i]) for i in range(N)]
    w = page.viewport_size["width"]
    return sorted((c for c in all_ if 20 < c["x"] < w - 80 and 90 < c["y"] < page.locator("#mpGrab").bounding_box()["y"] - 20), key=lambda c: c["far"])


# ---------------------------------------------------------------- 3D
def test_one_finger_turns_two_move_and_zoom_and_the_button_puts_it_back(page, app):
    f = in_3d(page)
    x, y = middle(page, "#view canvas")
    start = look(page)
    f.gesture(((x, y), (x + 90, y + 20)))
    turned = look(page)
    assert math.dist(turned["at"], start["at"]) > 0.1 * start["far"]
    assert turned["to"] == pytest.approx(start["to"]) and turned["far"] == pytest.approx(start["far"])
    f.gesture(((x - 40, y), (x - 40, y + 80)), ((x + 40, y), (x + 40, y + 80)))
    moved = look(page)
    assert math.dist(moved["to"], turned["to"]) > 0.05 * start["far"]
    assert moved["far"] == pytest.approx(turned["far"], rel=0.02)
    f.pinch(x, y, 60, 180)
    near = look(page)
    assert near["far"] < 0.6 * moved["far"]
    f.pinch(x, y, 180, 60)
    assert look(page)["far"] > 1.5 * near["far"]
    stays_put(page)
    expect(page.locator("[data-tab='3d']")).to_have_attribute("aria-current", "")  # nothing of it was a tap
    page.locator("#view .vfit").tap()
    back = look(page)
    assert back["to"] == pytest.approx(start["to"]) and back["at"] == pytest.approx(start["at"], abs=1e-3)


def test_tapping_a_camera_opens_its_photo_a_turn_or_a_pinch_over_it_does_not(page, app):
    f = in_3d(page)
    page.locator("#mpCams").tap()
    from_further(page, f)
    c = cameras(page)[0]
    at, here = (c["x"], c["y"]), page.locator("[data-tab='3d']")
    f.gesture((at, (at[0] + 3, at[1] + 30)))  # a turn that starts on it
    f.gesture((at, (at[0] + 40, at[1])), ((at[0] + 60, at[1] + 60), (at[0] + 90, at[1] + 60)))
    f.gesture((at, at), ((at[0] + 60, at[1]), (at[0] + 60, at[1])), steps=1)  # two fingers down and up
    f.gesture((at, (at[0] + 50, at[1])), steps=2)
    frames_drawn(page)
    expect(here).to_have_attribute("aria-current", "")
    page.locator("#view .vfit").tap()
    from_further(page, f)
    c = cameras(page)[0]
    page.touchscreen.tap(c["x"] + 6, c["y"] - 6)  # near it is enough
    expect(page.locator("[data-tab=photos]")).to_have_attribute("aria-current", "")
    expect(page.locator("#fvInfo b")).to_have_text(c["name"])
    expect(page.locator("#view")).to_have_attribute("data-cam", str(int(c["name"][1:3])))  # and it is marked in 3D
    page.go_back()  # as the tabs: not a step back
    expect(page.locator("#mpCards")).to_be_visible()


def test_the_thumbnail_is_chosen_with_the_fingers(page, app):
    progress(page)
    menu(page, "Choose the thumbnail")
    expect(page.locator("#thFrame")).to_be_visible()
    expect(page.locator("#mpPanel")).to_be_hidden()
    expect(page.locator("#loading")).to_be_hidden()
    fits(page, "choosing the thumbnail")
    frame, bar, say = (page.locator(s).bounding_box() for s in ("#thFrame", "#thBar", "#thSay"))
    assert say["y"] + say["height"] <= frame["y"] and frame["y"] + frame["height"] <= bar["y"]
    before = look(page)
    Fingers(page).pinch(*middle(page, "#view canvas"), 80, 200)
    assert look(page) != before
    page.locator("#view canvas").first.tap()  # a tap opens no photo here
    expect(page.locator("#thFrame")).to_be_visible()
    page.locator("#thSave").tap()
    expect(page.locator("#thFrame")).to_be_hidden()
    expect(page.locator("#mpPanel")).to_be_visible()
    assert (app.root / SCAN / ".ui" / "thumbnail.jpg").is_file()


def test_no_camera_opens_through_the_model_or_when_they_are_off(page, app):
    f = in_3d(page)
    x, y = middle(page, "#view canvas")
    page.locator("#mpCams").tap()
    f.pinch(x, y, 40, 160)  # the model fills the middle
    look(page)
    here = page.locator("[data-tab='3d']")
    page.touchscreen.tap(x, y)
    expect(here).to_have_attribute("aria-current", "")
    page.locator("#view .vfit").tap()
    page.locator("#mpCams").tap()
    expect(page.locator("#mpCams")).to_have_attribute("aria-pressed", "false")
    from_further(page, f)
    c = cameras(page)[0]
    page.touchscreen.tap(c["x"], c["y"])
    frames_drawn(page)
    expect(here).to_have_attribute("aria-current", "")


def test_the_layers_are_in_a_row_and_the_look_behind_its_button(page, app):
    f = in_3d(page)
    options, card = page.locator("#mpGrab"), page.locator("#mpPanelIn")
    expect(card).to_be_hidden()
    row = page.locator("#mpLayers button")
    expect(row).to_have_text(["Colour", "Plain", "Points"])  # only what there is, one tap away
    assert look(page)["on"] == ["Mesh"]  # and it is alone: no points around it
    options.tap()
    expect(card).to_be_visible()
    options.tap()
    expect(card).to_be_hidden()
    options.tap()
    x, _ = middle(page, "#view canvas")
    page.touchscreen.tap(x, card.bounding_box()["y"] - 40)  # beside it: closes it, and nothing else
    expect(card).to_be_hidden()
    expect(page.locator("[data-tab='3d']")).to_have_attribute("aria-current", "")
    x, y = middle(page, "#mpLayers")
    before = look(page)
    f.gesture(((x, y - 60), (x + 60, y - 60)))  # just over the row, the model still turns
    assert look(page)["at"] != before["at"]
    options.tap()
    for name, kind in (("Plain", "Mesh"), ("Points", "Points"), ("Colour", "Mesh")):
        row.filter(has_text=name).tap()
        expect(page.locator("#mpLayers [aria-pressed=true]")).to_have_text(name)
        page.wait_for_function(f"(k) => {{ const on = ({VIEW})().on; return on.length === 1 && on[0] === k; }}", arg=kind)
        expect(page.locator("#mpLook button").first).to_be_enabled(enabled=kind == "Mesh")
    for look_ in ("Wireframe", "Grey", "Colours"):
        page.locator("#mpLook button", has_text=look_).tap()
        expect(page.locator("#mpLook [aria-pressed=true]")).to_have_text(look_)
    page.locator("#viewOptsTog").tap()
    page.locator("#holesChk").tap()
    expect(page.locator("#holesInfo")).to_contain_text("textured mesh:")
    stays_put(page)


def test_the_model_opens_alone_and_a_button_shows_the_cameras(page, app, size):
    in_3d(page)
    button, shown = page.locator("#mpCams"), "() => document.querySelector('#layers input[data-layer=cameras]').checked"
    expect(button).to_have_attribute("aria-pressed", "false")
    assert not page.evaluate(shown)
    button.tap()
    expect(button).to_have_attribute("aria-pressed", "true")
    button.tap()
    expect(button).to_have_attribute("aria-pressed", "false")
    page.set_viewport_size({"width": 1280, "height": 800})  # wide: its Layers box, with the cameras as always
    expect(button).to_be_hidden()
    page.wait_for_function(shown)
    page.set_viewport_size({"width": size[0], "height": size[1]})
    expect(button).to_have_attribute("aria-pressed", "false")


class Growing:
    """The finished scan taken back to its cameras, its run going on: `made` puts a step's result there, as the run would."""

    def __init__(self, page, app):
        self.ws, self.job, self.kept = Workspace(app.root / SCAN), Job(page, SCAN), app.root.parent / f"{app.root.name}-later"
        shutil.copytree(self.ws.root, self.kept)
        for f in ("mesh/mesh_clean.ply", "mesh/textured.ply", ".stamps/clean", ".stamps/texture"):
            (self.ws.root / f).unlink()
        self.job.running(ALL, "clean")

    def made(self, stage):
        name = {"clean": "mesh_clean.ply", "texture": "textured.ply"}[stage]
        shutil.copyfile(self.kept / "mesh" / name, self.ws.mesh / name)
        self.ws.stamp(stage)
        if stage == "clean":
            self.job.running(ALL, "texture")
        else:
            self.job.snap = {**self.job.running(ALL, "texture"), "status": "done", "current": None, "stages": {s: {"status": "ok", "start": 1} for s in ALL}}


@pytest.fixture()
def growing(page, app):
    g = Growing(page, app)
    yield g
    shutil.rmtree(g.kept)


def test_layers_join_the_row_as_a_run_makes_them(page, growing):
    progress(page, tab="3d")
    row, on = page.locator("#mpLayers button"), page.locator("#mpLayers [aria-pressed=true]")
    expect(row).to_have_text(["Points"])
    growing.made("clean")
    expect(row).to_have_text(["Plain", "Points"])
    expect(on).to_have_text("Plain")
    growing.made("texture")
    expect(row).to_have_text(["Colour", "Plain", "Points"])
    expect(on).to_have_text("Colour")
    page.wait_for_function(f"() => {{ const on = ({VIEW})().on; return on.length === 1 && on[0] === 'Mesh'; }}")


def test_layers_join_the_row_while_a_model_is_still_on_its_way(page, growing):
    held = []
    page.route("**/mesh/clean.glb", lambda r: held.append(r))
    progress(page, tab="3d")
    row = page.locator("#mpLayers button")
    expect(row).to_have_text(["Points"])
    growing.made("clean")
    expect(row).to_have_text(["Plain", "Points"])  # it can be a long download: the row does not wait for it
    growing.made("texture")
    expect(row).to_have_text(["Colour", "Plain", "Points"])
    expect(page.locator("#loading")).to_be_hidden()  # the finished model is there, the other one still on its way
    page.wait_for_function(f"() => {{ const on = ({VIEW})().on; return on.length === 1 && on[0] === 'Mesh'; }}")
    page.unroute("**/mesh/clean.glb")
    for r in held:
        r.continue_()
    row.filter(has_text="Plain").tap()
    expect(page.locator("#mpLayers [aria-pressed=true]")).to_have_text("Plain")
    page.wait_for_function(f"() => {{ const on = ({VIEW})().on; return on.length === 1 && on[0] === 'Mesh'; }}")


@pytest.mark.console_error("ERR_FAILED|Failed to fetch")  # the connection that is gone
@pytest.mark.parametrize("lost", ["mesh/clean.glb", "state"])
def test_layers_join_the_row_after_the_connection_was_gone(page, growing, lost):
    progress(page, tab="3d")
    row = page.locator("#mpLayers button")
    expect(row).to_have_text(["Points"])
    expect(page.locator("#loading")).to_be_hidden()
    tries = []
    page.route(f"**/{lost}", lambda r: (tries.append(1), r.abort() if len(tries) == 1 else r.continue_()))
    growing.made("clean")
    expect(row).to_have_text(["Plain", "Points"])
    row.filter(has_text="Plain").tap()
    page.wait_for_function(f"() => {{ const on = ({VIEW})().on; return on.length === 1 && on[0] === 'Mesh'; }}")


def test_the_edited_model_and_what_is_out_of_date_are_in_the_row(page, app):
    ws = Workspace(app.root / SCAN)
    (ws.mesh / "custom").mkdir()
    shutil.copy(ws.mesh / "mesh_clean.ply", ws.mesh / "custom" / "mesh_clean.ply")
    ws.record("sfm", {**ws.load_manifest().get("sfm", {}), "masked_features": True})
    ws.stamp("mask")
    later = time.time() + 60
    os.utime(ws.root / ".stamps" / "mask", (later, later))
    progress(page, tab="3d")
    expect(page.locator("#mpLayers [aria-pressed=true]")).to_have_text("Edited")
    marked = page.locator("#mpLayers button:has(.icon-clock-exclamation)")
    expect(marked.filter(has_text="Colour")).to_have_count(1)
    marked.filter(has_text="Colour").tap()
    expect(page.locator("#mpOld")).to_have_text("Out of date: made before the masks changed: re-run from SfM.")
    fits(page, "out of date")


def test_which_way_is_up_opens_from_the_panel_and_a_tap_chooses_the_floor(page, app):
    f = in_3d(page)
    page.locator("#mpGrab").tap()
    page.locator("#mpUp").tap()
    tools = page.locator("#orientPanel")
    expect(tools).to_be_visible()
    expect(page.locator("#mpPanel")).to_be_hidden()
    expect(tools.locator("#orHelp")).to_contain_text("Tap a flat spot")
    assert "click" not in tools.inner_text().lower()
    fits(page, "which way is up")
    page.locator("#orFloor").tap()
    expect(page.locator("#orFloor")).to_have_text("Tap the spot…")
    x, y = middle(page, "#view canvas")
    f.pinch(x, y, 60, 100)  # not a choice
    f.gesture(((x, y), (x + 40, y)))
    expect(page.locator("#orFloor")).to_have_text("Tap the spot…")
    page.touchscreen.tap(x, y)
    expect(page.locator("#orFloor")).to_have_text("Tap the floor…")
    expect(page.locator("#orMsg")).to_contain_text("rests on")
    page.locator("#mpOrClose").tap()  # turned and not saved: it asks
    expect(page.locator(".mp-sheet h2")).to_have_text("Save which way is up?")
    page.locator(".mp-sheet [data-close]").tap()
    expect(tools).to_be_visible()
    page.locator("#mpOrClose").tap()
    page.locator(".mp-sheet [data-button='1']").tap()  # Don't save
    expect(tools).to_be_hidden()
    expect(page.locator("#mpGrab")).to_be_visible()
    assert not json.loads(app.get(f"/api/workspaces/{SCAN}/state"))["orientation"]["user"]


# ---------------------------------------------------------------- Photos
def test_a_swipe_goes_to_the_next_photo_and_back(page, app):
    f = in_photos(page)
    x, y = middle(page, "#fvCanvas")
    pos = page.locator("#fvPos")
    f.gesture(((x + 60, y), (x - 60, y)))
    expect(pos).to_have_text(f"2 / {N}")
    expect(page.locator("#strip .thumb.sel")).to_have_attribute("data-frame", "f01.jpg")
    f.gesture(((x - 60, y), (x + 60, y)))
    expect(pos).to_have_text(f"1 / {N}")
    f.gesture(((x - 60, y), (x + 60, y)))  # none before the first
    f.gesture(((x, y - 60), (x + 30, y + 60)))  # up and down is no swipe
    expect(pos).to_have_text(f"1 / {N}")
    # while the finger is down the next one comes in, and goes back if it was not far enough
    before = page.evaluate(BOX)
    f.down(0, (x, y))
    f.move({0: (x - 20, y)})
    f.move({0: (x - 40, y)})
    frames_drawn(page)
    pulled = page.evaluate(BOX)
    assert pulled[0] <= before[0] - 36
    page.wait_for_function("(t) => performance.now() > t", arg=page.evaluate("performance.now()") + 260)  # slowly: not a flick
    f.up(0)
    assert page.evaluate(BOX) == before
    expect(pos).to_have_text(f"1 / {N}")
    stays_put(page)


def test_a_pinch_zooms_the_photo_and_a_drag_then_moves_it(page, app):
    f = in_photos(page)
    x, y = middle(page, "#fvCanvas")
    wide = lambda b: b[2] - b[0]  # noqa: E731
    whole = page.evaluate(BOX)
    f.pinch(x, y, 80, 160)
    big = page.evaluate(BOX)
    assert wide(big) == pytest.approx(2 * wide(whole), rel=0.1)
    f.gesture(((x, y), (x - 40, y)))  # a drag, not a swipe
    moved = page.evaluate(BOX)
    assert moved[0] == pytest.approx(big[0] - 40, abs=3) and wide(moved) == pytest.approx(wide(big), abs=3)
    expect(page.locator("#fvPos")).to_have_text(f"1 / {N}")
    for _ in range(4):
        f.gesture(((x + 120, y), (x - 120, y)))
    assert page.evaluate("() => { const c = document.querySelector('#fvCanvas'), d = c.getContext('2d').getImageData(c.width - 2, c.height / 2, 1, 1).data; return d[2]; }") > 60  # its edge stops at the screen's
    f.pinch(x, y, 200, 60)
    assert page.evaluate(BOX) == whole
    f.gesture(((x + 60, y), (x - 60, y)))
    expect(page.locator("#fvPos")).to_have_text(f"2 / {N}")
    stays_put(page)


def test_photo_subject_mask_the_strip_flagged_and_the_view_from_a_camera(page, app):
    ws = Workspace(app.root / SCAN)
    from PIL import Image
    Image.new("L", (320, 240), 0).save(ws.mask_for("f07.jpg"))  # nothing found in this one
    in_photos(page)
    expect(page.locator("#fvSeg button:visible")).to_have_text(["Photo", "Subject", "Mask"])
    expect(page.locator("#fvSeg .on")).to_have_text("Photo")
    dark = "() => { const d = document.querySelector('#fvCanvas').getContext('2d').getImageData(4, document.querySelector('#fvCanvas').height / 2, 1, 1).data; return d[0] + d[1] + d[2]; }"
    photo = page.evaluate(dark)
    page.locator("#fvSeg [data-fv=overlay]").tap()
    assert page.evaluate(dark) < photo  # the background is veiled
    page.locator("#fvSeg [data-fv=mask]").tap()
    assert page.evaluate(dark) == 0
    page.locator("#fvSeg [data-fv=photo]").tap()
    page.locator("#strip .thumb").nth(3).tap()
    expect(page.locator("#fvPos")).to_have_text(f"4 / {N}")
    expect(page.locator("#strip .thumb.bad")).to_have_count(1)  # flagged ones have a dot
    page.locator("[data-ff=flagged]").tap()
    expect(page.locator("#fvInfo .chip:visible")).to_contain_text(["the mask found no subject"])
    expect(page.locator("#strip .thumb:visible").first).to_be_visible()
    shown = page.locator("#strip .thumb:visible").evaluate_all("(t) => t.map((x) => x.dataset.frame)")
    assert "f07.jpg" in shown and len(shown) < N
    page.locator("[data-ff=all]").tap()
    page.locator("#strip .thumb").nth(5).tap()
    page.locator("#fvCam").tap()
    expect(page.locator("[data-tab='3d']")).to_have_attribute("aria-current", "")
    expect(page.locator("#view")).to_have_attribute("data-cam", "5")
    c = page.evaluate(CAMERA, [SCAN, 5])
    assert c["far"] < 0.1 * look(page)["far"]  # the eye is at that camera, although 3D had not been open yet


def test_hundreds_of_photos_load_only_the_thumbnails_near_the_screen(page, app):
    ws = Workspace(app.root / SCAN)
    for i in range(N, 300):
        os.link(ws.frames / "f00.jpg", ws.frames / f"f{i}.jpg")
    asked = set()
    page.on("request", lambda r: "/thumb/frames/" in r.url and asked.add(r.url))
    progress(page, tab="photos")
    expect(page.locator("#fvPos")).to_have_text("1 / 300")
    expect(page.locator("#strip .thumb")).to_have_count(300)
    page.wait_for_function("() => { const s = document.querySelector('#strip'), i = [...s.querySelectorAll('img:not(.mask)')].filter((x) => x.getBoundingClientRect().left < innerWidth); return i.length && i.every((x) => x.complete && x.naturalWidth); }")
    assert 0 < len(asked) < 100
    page.locator("#strip").evaluate("(s) => { s.scrollLeft = s.scrollWidth; }")
    page.locator("#strip .thumb").last.tap()
    expect(page.locator("#fvPos")).to_have_text("300 / 300")


# ---------------------------------------------------------------- the camera path
def broken_path(app):
    ws = Workspace(app.root / SCAN)
    broken = {"ok": False, "checked": True, "collapsed": False, "jumps": [{"from": 3, "to": 4, "ratio": 711.8}], "jump_count": 1, "far": [], "far_count": 0}
    ws.record("sfm", {**ws.load_manifest().get("sfm", {}), "frames": N, "registered": N, "camera_path": broken})
    ws.record_diagnostics("sfm", [d.as_dict() for d in checks.camera_path_diags(broken)])


def test_the_path_s_map_moves_zooms_and_opens_the_camera_you_tap(page, app):
    broken_path(app)
    progress(page)
    page.locator("#mpAll > summary").tap()
    page.locator("[data-unfold=sfm]").tap()
    page.locator("[data-viewpath]").first.tap()
    dots, f = page.locator("#cpvMap .cpv-cam"), Fingers(page)
    expect(dots).to_have_count(N)
    page.locator(".cpv-win").evaluate("(w) => Promise.all(w.getAnimations().map((a) => a.finished))")
    expect(page.locator("#cpvBody .mp-hint")).to_have_text("Pinch to zoom · tap a camera for its photo")
    fits(page, "the path")
    where = lambda: dots.evaluate_all("(d) => d.map((c) => [+c.getAttribute('cx'), +c.getAttribute('cy')])")  # noqa: E731
    x, y = middle(page, "#cpvMap")
    start = where()
    f.gesture(((x, y), (x + 30, y + 20)))
    moved = where()
    assert moved[0] == pytest.approx([start[0][0] + 30, start[0][1] + 20], abs=1)
    expect(page.locator("#cpvBody .mp-hint")).to_have_count(0)
    f.pinch(x, y, 100, 150)
    big = where()
    assert math.dist(big[0], big[6]) == pytest.approx(1.5 * math.dist(start[0], start[6]), rel=0.05)
    page.locator("#cpvReset").tap()
    b = page.locator("#cpvMap [data-jump] line").last.bounding_box()  # the red jump says what it is
    page.touchscreen.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    expect(page.locator("#cpvSay")).to_have_text("Keyframes 3 → 4 don't connect")
    expect(page.locator("#pathView")).to_be_visible()
    stays_put(page)
    dx, dy = middle(page, "#cpvMap .cpv-cam[data-k='7']")
    page.touchscreen.tap(dx + 8, dy + 5)
    expect(page.locator("#pathView")).to_be_hidden()
    expect(page.locator("[data-tab=photos]")).to_have_attribute("aria-current", "")
    expect(page.locator("#fvPos")).to_have_text(f"8 / {N}")


# ---------------------------------------------------------------- the page itself never zooms
def bars_put(page, bar=None):
    """The page is not zoomed, and the bars are whole on the screen."""
    page.wait_for_timeout(120)  # a zoom would show
    stays_put(page)
    for b in [".mp-bar", *([bar] if bar else [])]:
        r = page.locator(b).bounding_box()
        assert r["x"] >= 0 and r["y"] >= 0 and r["y"] + r["height"] <= page.evaluate("innerHeight"), b


def test_only_the_model_the_photo_and_the_map_zoom_never_the_page(page, app):
    broken_path(app)
    f = Fingers(page)

    def tried(where, bar=None, taps=True):
        """Pinch open and double-tap on `where`, then pinch with one finger there and one on each bar."""
        x, y = middle(page, where)
        f.pinch(x, y, 40, 180)
        bars_put(page, bar)
        for _ in range(2 if taps else 0):
            f.gesture(((x, y), (x, y)), steps=0)
        bars_put(page, bar)
        for other in [".mp-bar h1", *([bar] if bar else [])]:
            ox, oy = middle(page, other)
            if abs(oy - y) > 60:
                away = 40 if oy < y else -40
                f.gesture(((x, y), (x, y + away)), ((ox, oy), (ox, oy - away / 4)))
                bars_put(page, bar)

    page.goto("/")
    expect(page.locator(f"#mpCards [data-open={SCAN}]")).to_be_visible()
    tried(".mp-bar h1", "#mpNewBtn")
    tried("#mpHome .mp-scroll", "#mpNewBtn")
    page.locator("#mpNewBtn").tap()
    tried("#mpNew .mp-scroll h2, #mpNew .mp-scroll", "#mpNew .mp-foot")
    page.go_back()

    progress(page)
    tried("#mpProgress h2", "#mpTabs")
    f.pinch(*middle(page, "#mpTabs"), 60, 200)
    bars_put(page, "#mpTabs")
    page.locator("#mpMenu").tap()
    expect(page.locator(".mp-sheet")).to_be_visible()
    tried(".mp-sheet-in", taps=False)  # a tap there chooses
    page.locator(".mp-sheet .mp-item", has_text="Export").tap()
    expect(page.locator(".ex-win")).to_be_visible()
    page.locator(".ex-win").evaluate("(w) => Promise.all(w.getAnimations().map((a) => a.finished))")
    tried(".ex-head")
    page.locator(".ex-x").tap()

    page.locator("[data-tab='3d']").tap()
    expect(page.locator("#loading")).to_be_hidden()
    before = look(page)["far"]
    f.pinch(*middle(page, "#view canvas"), 80, 160)
    assert look(page)["far"] < 0.8 * before  # the model does
    tried("#view canvas", "#mpTabs")
    page.locator("#mpGrab").tap()
    tried("#mpPanelIn", "#mpTabs", taps=False)

    page.locator("[data-tab=photos]").tap()
    page.wait_for_function(f"({BOX})()")
    before = page.evaluate(BOX)
    f.pinch(*middle(page, "#fvCanvas"), 80, 140)
    frames_drawn(page)
    after = page.evaluate(BOX)
    assert after[2] - after[0] > 1.3 * (before[2] - before[0])  # so does the photo
    tried("#fvCanvas", "#mpTabs")
    tried("#strip", "#mpTabs", taps=False)
    tried("#fvSeg", "#mpTabs", taps=False)

    page.locator("[data-tab=progress]").tap()
    page.locator("#mpAll > summary").tap()
    page.locator("[data-unfold=sfm]").tap()
    page.locator("[data-viewpath]").first.tap()
    page.locator(".cpv-win").evaluate("(w) => Promise.all(w.getAnimations().map((a) => a.finished))")
    spread = lambda: page.locator("#cpvMap .cpv-cam").evaluate_all("(d) => Math.abs(d[0].getAttribute('cx') - d[6].getAttribute('cx')) + Math.abs(d[0].getAttribute('cy') - d[6].getAttribute('cy'))")  # noqa: E731
    before = spread()
    f.pinch(*middle(page, "#cpvMap"), 80, 160)
    assert spread() > 1.5 * before  # and the map
    tried("#cpvMap")
    tried(".cpv-head")

    for path in ("/help", "/about", f"/edit#{SCAN}"):
        page.goto(path)
        expect(page.locator(".mp-bar")).to_be_visible()
        tried(".page h1, .mp-note h2")


def test_what_scrolls_still_scrolls_and_a_slider_still_slides(page, app, size):
    f = Fingers(page)
    page.set_viewport_size({"width": size[0], "height": 300})  # a list longer than the screen
    page.goto("/")
    x, y = middle(page, "#mpCards .pic")  # from a picture too: it clips its corners, and is no scroller
    f.gesture(((x, y), (x, y - 80)))
    page.wait_for_function("() => document.querySelector('#mpHome .mp-scroll').scrollTop > 20")
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.goto("/help")
    expect(page.locator(".mp-bar")).to_be_visible()
    f.gesture(((180, 600), (180, 200)))
    page.wait_for_function("() => document.querySelector('.page').scrollTop > 200")
    in_photos(page)
    page.locator("#strip").evaluate("(s) => { s.style.paddingRight = '300px'; }")  # as with more photos
    x, y = middle(page, "#strip .thumb:nth-child(5) img")
    f.gesture(((x, y), (x - 160, y)))
    page.wait_for_function("() => document.querySelector('#strip').scrollLeft > 40")
    page.wait_for_timeout(500)  # come to rest: a tap before only stops it
    in_3d(page)
    page.locator("#mpGrab").tap()
    page.locator("#viewOptsTog").tap()
    page.locator("#mpLayers button", has_text="Points").tap()
    page.locator("#ptSize").scroll_into_view_if_needed()
    b = page.locator("#ptSize").bounding_box()
    was, y = page.locator("#ptSize").input_value(), b["y"] + b["height"] / 2
    f.gesture(((b["x"] + b["width"] * 0.3, y), (b["x"] + b["width"] * 0.8, y)))
    assert float(page.locator("#ptSize").input_value()) > float(was)


GUARDS = {"css": ("html, body { touch-action: pan-x pan-y; }", ""),
          "touches": ("for (const type of ['touchstart', 'gesturestart'])", "for (const type of [])"),
          "limit": ("', maximum-scale=1, user-scalable=no'", "''")}


def without(page, *guards):
    """Serve the page without some of what keeps it from zooming."""
    def serve(route):
        got = route.fetch()
        text = got.text()
        for g in guards:
            text = text.replace(*GUARDS[g])
        route.fulfill(response=got, body=text)
    for g in guards:
        assert any(GUARDS[g][0] in page.request.get(f).text() for f in ("/phone.css", "/phone.js")), g
    page.route(PHONE_FILES, serve)


PHONE_FILES = re.compile(r"/phone\.(css|js)$")


def test_a_browser_that_ignores_the_page_s_limits_still_does_not_zoom_it(page, app):
    """Chrome's "Force enable zoom" ignores the viewport's limit and lets a pinch through touch-action."""
    without(page, "css", "limit")
    page.goto("/")
    expect(page.locator(f"#mpCards [data-open={SCAN}]")).to_be_visible()
    Fingers(page).pinch(*middle(page, "#mpHome .mp-scroll"), 80, 260)
    bars_put(page, "#mpNewBtn")


def test_a_page_the_browser_opens_zoomed_comes_back_to_its_size(page, app):
    without(page, *GUARDS)
    page.goto("/")
    expect(page.locator(f"#mpCards [data-open={SCAN}]")).to_be_visible()
    Fingers(page).pinch(*middle(page, "#mpHome .mp-scroll"), 80, 260)
    page.wait_for_function("() => visualViewport.scale > 1.5")  # as it was before
    page.reload()
    page.wait_for_timeout(300)
    assert page.evaluate("visualViewport.scale") > 1.5  # the browser keeps it
    page.unroute(PHONE_FILES)
    page.reload()
    page.wait_for_function("() => visualViewport.scale === 1")
    bars_put(page, "#mpNewBtn")


# ---------------------------------------------------------------- hints, turning the phone, a wide window
def test_each_view_has_one_hint_until_it_is_touched(page, app):
    f = in_3d(page)
    hint = page.locator(".mp-hint")
    expect(hint).to_have_text("One finger turns · two fingers move and zoom")
    x, y = middle(page, "#view canvas")
    f.down(0, (x, y))
    expect(hint).to_have_count(0)
    f.up(0)
    page.locator("[data-tab=photos]").tap()
    expect(hint).to_have_text("Swipe for the next · pinch to zoom")
    page.locator("[data-tab='3d']").tap()  # left without touching it: it was shown
    expect(hint).to_have_count(0)
    page.reload()
    expect(page.locator("#mpLayers [aria-pressed=true]")).to_have_text("Colour")
    page.locator("[data-tab=photos]").tap()
    expect(page.locator("#fvPos")).to_have_text(f"1 / {N}")
    expect(hint).to_have_count(0)


def test_an_empty_scan_has_no_hint(page, app):
    progress(page, EMPTY, tab="3d")
    expect(page.locator("#mpEmpty")).to_be_visible()
    expect(page.locator(".mp-hint")).to_have_count(0)


def test_sideways_the_model_and_the_photo_keep_most_of_the_screen(page, app, size):
    in_3d(page)
    page.set_viewport_size({"width": size[1], "height": size[0]})
    page.locator("#mpGrab").tap()
    fits(page, "sideways: the panel")
    panel = page.locator("#mpPanel").bounding_box()
    assert panel["width"] < 0.62 * size[1] and panel["y"] >= page.locator(".mp-bar").bounding_box()["height"] - 1
    page.locator("#mpUp").scroll_into_view_if_needed()
    page.locator("#mpUp").tap()
    fits(page, "sideways: which way is up")
    page.locator("#mpOrClose").tap()
    page.locator("[data-tab=photos]").tap()
    expect(page.locator("#fvPos")).to_have_text(f"1 / {N}")
    fits(page, "sideways: Photos")
    assert page.locator("#fvStage").bounding_box()["width"] > 0.55 * size[1]


def test_a_wide_window_gets_its_views_back(page, app, size):
    in_photos(page)
    page.locator("#strip .thumb").nth(4).tap()
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator("#fvSeg button:visible")).to_have_text(["Photo", "Overlay", "Compare", "Side by side", "Mask"])
    page.locator("#fvSeg [data-fv=compare]").click()
    page.locator("#pvTabs [data-value='3d']").click()
    expect(page.locator("#film #strip .thumb")).to_have_count(N)
    expect(page.locator("#strip .sel")).to_have_count(0)
    expect(page.locator("#layers #viewOpts")).to_be_visible()
    for layer in ("cameras", "sparse", "textured"):
        expect(page.locator(f"#layers [data-layer={layer}]")).to_be_checked()
    assert sorted(look(page)["on"]) == ["Mesh", "Points"]
    expect(page.locator("#mpPanel")).to_be_hidden()
    page.locator("#orientBtn").click()
    expect(page.locator("#orFloor")).to_have_text("Click the floor…")
    expect(page.locator("#mpOrHead")).to_be_hidden()
    page.set_viewport_size({"width": size[0], "height": size[1]})
    expect(page.locator("#orFloor")).to_have_text("Tap the floor…")
    page.locator("#mpOrClose").tap()
    page.locator("[data-tab=photos]").tap()
    expect(page.locator("#fvSeg .on")).to_have_text("Subject")  # Compare is the wide layout's


# ---------------------------------------------------------------- pull down to reload
def reloads(page, do):
    """Did the page load again after `do()`?"""
    page.evaluate("window.sameLoad = true")
    do()
    page.wait_for_timeout(400)
    page.wait_for_load_state()
    return not page.evaluate("window.sameLoad === true")


def test_pulling_down_reloads_and_stays_on_the_same_screen(page, app):
    progress(page, tab="progress")
    f = Fingers(page)
    bar, view = middle(page, "#mpTitle"), middle(page, "#mpProgress")
    assert not reloads(page, lambda: f.gesture((bar, (bar[0], bar[1] + 60)))), "too short"
    assert page.locator(".mp-pull.ready").count() == 0
    f.down(0, view)
    for k in range(1, 7):
        f.move({0: (view[0], view[1] + 20 * k)})
    expect(page.locator(".mp-pull.ready")).to_be_visible()
    stays_put(page)
    bars_put(page, "#mpTabs")
    f.move({0: (view[0], view[1] + 20)})  # back up: changed your mind
    assert not reloads(page, lambda: f.up(0))
    assert reloads(page, lambda: f.gesture((view, (view[0], view[1] + 130))))
    expect(page.locator("#mpTitle")).to_have_text(SCAN)
    expect(page.locator("[data-tab=progress][aria-current]")).to_be_visible()
    for tab in ("3d", "photos"):  # there, from the top bar
        page.locator(f"[data-tab='{tab}']").tap()
        assert reloads(page, lambda: f.gesture((bar, (bar[0], bar[1] + 130)))), tab
        expect(page.locator(f"[data-tab='{tab}'][aria-current]")).to_be_visible()


def test_what_is_not_a_pull_does_not_reload(page, app):
    f = in_3d(page)
    down = lambda at: (at, (at[0], at[1] + 130))  # noqa: E731
    view = middle(page, "#view canvas")
    assert not reloads(page, lambda: f.gesture(down((view[0], view[1] - 60)))), "turning the model"
    bar = middle(page, "#mpTitle")
    assert not reloads(page, lambda: f.gesture((bar, (bar[0] + 90, bar[1] + 100)))), "sideways"
    assert not reloads(page, lambda: f.gesture(down((bar[0] - 40, bar[1])), down((bar[0] + 40, bar[1])))), "two fingers"
    page.locator("[data-tab=photos]").tap()
    assert not reloads(page, lambda: f.gesture(down(middle(page, "#fvCanvas")))), "a photo"
    page.locator("#mpMenu").tap()
    expect(page.locator(".mp-sheet")).to_be_visible()
    assert not reloads(page, lambda: f.gesture(down(middle(page, ".mp-sheet-in")))), "a menu"
    page.goto("/help")
    expect(page.locator(".mp-bar")).to_be_visible()  # its scripts have run
    text = middle(page, "#page")
    page.locator("#page").evaluate("(e) => { e.scrollTop = 900; }")
    assert not reloads(page, lambda: f.gesture(down(text))), "scrolling back up"
    page.goto("/about")  # at its top
    expect(page.locator(".mp-bar")).to_be_visible()
    assert reloads(page, lambda: f.gesture(down((text[0], text[1] - 100)))), "a page at its top"


def test_a_tap_right_after_a_quick_swipe_counts(page, app):
    f = in_photos(page)
    x, y = middle(page, "#fvCanvas")
    f.gesture(((x + 80, y), (x - 80, y)), steps=8)
    page.locator("#mpMenu").tap()
    expect(page.locator(".mp-sheet")).to_be_visible()
    page.locator(".mp-sheet [data-close]").tap()
    page.locator("[data-tab='3d']").tap()
    f.gesture(((x + 80, y), (x - 80, y)), steps=8)
    page.locator("[data-tab=progress]").tap()
    expect(page.locator("[data-tab=progress][aria-current]")).to_be_visible()
