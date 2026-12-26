"""The capture check on a phone (#73): after an upload the computer looks at the video up to the cameras and says
whether it is good enough. These are the screens; the rules are in test_capture.py, what the server does with a
verdict in test_capture_run.py. No reconstruction runs: the runs' answers are made up."""

import json
import re
import time

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from motiongrammetry import capture  # noqa: E402
from motiongrammetry.workspace import Workspace  # noqa: E402
from scan_fixture import EMPTY, SCAN  # noqa: E402
from test_phone import ALL, Job, browser_context_args, fits, give_video, home, menu, progress, scans, size, video  # noqa: E402, F401
from ui import network  # noqa: E402

WHO = {"subject": None, "coverage": None}


def measured(n=60, seen=lambda k: True, arc=360, **more):
    """What capture.measure finds in `n` pictures taken along `arc` degrees around the object."""
    cams = [{"k": k, "a": round(arc * k / n % 360, 1), "r": 1.0, "seen": seen(k)} for k in range(n)]
    return {"keyframes": n, "placed": n, "blurred": 0.0, "motion": 0.02, "path": {}, "cams": cams, "object": "masks", **more}


SIDE = measured(arc=230)
FAST = measured(placed=7, motion=0.2, cams=[{"k": k, "a": 40.0 * k, "r": 1 + k / 10, "seen": True} for k in range(7)])


def judged(app, m, name=SCAN, stage="sfm", **more):
    """The scan as the check left it: its cameras placed, nothing after them, and the verdict on `m`."""
    ws = Workspace(app.root / name)
    for f in ("mvs/scene_mesh.ply", "mesh/mesh_clean.ply", "mesh/textured.ply"):
        (ws.root / f).unlink(missing_ok=True)
    for s in ("mvs", "clean", "texture"):
        (ws.root / ".stamps" / s).unlink(missing_ok=True)
    give_video(app, name)
    import os

    old = (ws.output_mtime("frames") or time.time()) - 100
    os.utime(ws.root / ".ui" / "clip.mp4", (old, old))
    v = {**capture.decide(m, WHO), "made": time.time(), **more}
    (ws.root / ".ui" / "capture.json").write_text(json.dumps(v))
    return v


# ---------------------------------------------------------------- the upload starts it
def test_a_new_scan_is_checked_as_soon_as_its_video_is_there(page, app, video):
    home(page)
    page.locator("#mpNewBtn").tap()
    page.locator("#mpName").fill("toy")
    job, held = Job(page, "toy"), []
    page.route("**/upload?*", lambda r: held.append(r))
    page.locator("#mpFilm").set_input_files(video)
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "upload")
    then = json.loads((app.root / "toy" / ".ui" / "upload.json").read_text())["then"]
    assert then == {"stages": ALL, "options": {}, "check": WHO}  # already now, should the page not live to see the end
    with page.expect_response("**/answers"):
        page.locator("[data-choice=figure]").tap()
    with page.expect_response("**/answers"):
        page.locator("[data-choice=partial]").tap()
    then = json.loads((app.root / "toy" / ".ui" / "upload.json").read_text())["then"]
    assert then["check"] == {"subject": "figure", "coverage": "partial"}
    assert then["options"]["mask_model"] == "object-hq" and then["options"]["print_mode"] == "shell"
    job.checking()
    held[0].continue_()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    assert job.asked == []  # the page did not start it: the computer did
    assert page.evaluate("document.querySelector('#mpProgress').scrollTop") == 0
    expect(page.locator("#mpNow h2")).to_have_text("Checking your capture")
    expect(page.locator("#mpNow")).to_contain_text("Stay near the object: you'll know in a few minutes whether to film it again.")
    expect(page.locator("#mpNow")).to_contain_text("You can lock your phone now.")
    expect(page.locator("#mpRunT")).to_have_text("Pick keyframes")
    expect(page.locator("#mpRunL")).to_contain_text("Step 1 of 3")
    fits(page, "checking")
    expect(page.locator("#mpNow details")).not_to_have_attribute("open", "")  # both answered: folded
    page.locator("#mpBack").tap()
    job.checking("sfm")
    page.route("**/api/workspaces", lambda r: r.fulfill(json=[{**w, "job": "running", "checking": True} if w["name"] == "toy" else w for w in r.fetch().json()]))
    expect(page.locator("[data-open=toy] .st")).to_have_text(re.compile(r"Checking the capture · \d+%"))
    fits(page, "the list, checking")


@pytest.mark.console_error("ERR_FAILED")  # the signal that is gone
def test_answers_are_told_again_when_the_signal_was_gone(page, app):
    give_video(app)
    job = Job(page, EMPTY)
    job.checking()
    told, down = [], [True]

    def answers(route):
        if down[0]:
            return route.abort()
        told.append(json.loads(route.request.post_data))
        route.fulfill(json={"used": "run"})

    page.route("**/answers", answers)
    progress(page, EMPTY, "check")
    expect(page.locator("#mpNow details")).to_have_attribute("open", "")  # nothing said yet
    with page.expect_event("requestfailed"):
        page.locator("[data-choice=turntable]").tap()
    down[0] = False
    with page.expect_response("**/answers"):
        pass
    assert told[-1]["check"] == {"subject": None, "coverage": "turntable"} and told[-1]["options"]["mask_sfm"] is True


def test_manual_starts_nothing_by_itself(page, app, video):
    judged(app, SIDE)
    ran = len(json.loads(app.get(f"/api/workspaces/{SCAN}/history")))
    progress(page)
    page.locator("#modeTabs [data-value=manual]").tap()
    page.locator("[data-act=refilm]").tap()
    page.locator("[data-button='0']").tap()
    page.locator("#mpFile").set_input_files(video)
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "start")
    page.locator("#mpBack").tap()
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("New video: not started yet")
    assert scans(app)[SCAN].endswith(".mp4") and json.loads((app.root / SCAN / ".ui" / "meta.json").read_text())["video"]
    assert len(json.loads(app.get(f"/api/workspaces/{SCAN}/history"))) == ran


# ---------------------------------------------------------------- the verdicts
def test_a_good_capture_goes_on_and_says_so(page, app):
    v = judged(app, measured())
    assert v["verdict"] == "good"
    job = Job(page, SCAN)
    job.snap = {**job.running(ALL, "mvs"), "checking": False, "capture": v}
    progress(page, kind="run")
    expect(page.locator("#mpNow .mp-note-box")).to_have_text("Good capture. Building the full model now. You can put your phone away.")
    expect(page.locator("#mpRunL")).to_contain_text("Step 4 of 6")
    expect(page.locator(".mp-ring circle")).to_have_count(61)
    expect(page.locator(".mp-ring path")).to_have_count(0)
    fits(page, "good")


def test_a_missing_side_waits_and_can_be_built_anyway(page, app):
    judged(app, SIDE)
    job = Job(page, SCAN)
    home(page)
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("Needs you: a side is missing")
    fits(page, "the list, a side missing")
    progress(page, kind="gap")
    expect(page.locator("#mpNow h2")).to_have_text("A side is missing")
    expect(page.locator("#mpNow")).to_contain_text("the left side was not filmed")
    expect(page.locator(".mp-ring path")).to_have_count(1)
    expect(page.locator(".mp-ring")).to_contain_text("missing")
    expect(page.locator("#mpNow .mp-big")).to_have_text(["Film just this side", "Film all of it again", "Build it anyway"])
    fits(page, "a side missing")
    page.locator("[data-act=build]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "run")
    assert job.asked[0]["stages"] == ["mvs", "clean", "texture"] and "check" not in job.asked[0]


def test_film_again_says_why_and_shows_the_pictures(page, app):
    judged(app, FAST)
    home(page)
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("Film again: the video moves too fast")
    progress(page, kind="again")
    expect(page.locator("#mpNow h2")).to_have_text("Film it again")
    expect(page.locator("#mpNow")).to_contain_text("Only 7 of 60 pictures could be placed. The camera moved too fast")
    expect(page.locator("#mpNow .mp-note-box")).to_contain_text("Next time: walk slower")
    expect(page.locator("#mpNow .mp-big")).to_have_text(["Film again", "Look at the pictures", "Build it anyway"])
    fits(page, "film again")
    page.locator("[data-act=photos]").tap()
    expect(page.locator("#fvPos")).to_be_visible()


def test_filming_again_asks_first_and_checks_the_new_video(page, app, video):
    judged(app, SIDE)
    progress(page, kind="gap")
    old = scans(app)[SCAN]
    page.locator("[data-act=refilm]").tap()
    expect(page.locator(".mp-sheet")).to_contain_text("The new video replaces the current one when its upload is complete. Until then, nothing changes.")
    fits(page, "asking before the video goes")
    page.locator("[data-close]").tap()
    expect(page.locator("#mpNow h2")).to_have_text("A side is missing")
    page.locator("[data-act=refilm]").tap()
    page.locator("[data-button='0']").tap()
    expect(page.locator("#mpTitle")).to_have_text("Film again")
    assert scans(app)[SCAN] == old
    job = Job(page, SCAN)
    job.checking()
    page.locator("#mpFile").set_input_files(video)
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    assert scans(app)[SCAN] != old


def test_start_and_carry_on_check_the_capture_too(page, app):
    give_video(app)
    job = Job(page, EMPTY)
    progress(page, EMPTY, "start")
    page.locator("[data-choice=around]").tap()
    page.locator("[data-act=go]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    assert job.asked[0]["check"] == {"subject": None, "coverage": "around"} and job.asked[0]["stages"] == ALL


def test_on_a_computer_a_run_asks_for_no_check(page, app):
    give_video(app)
    page.set_viewport_size({"width": 1280, "height": 800})
    job = Job(page, EMPTY)
    page.goto(f"/?open=assist&step=frames#{EMPTY}")
    page.locator("#asGo").click()
    page.wait_for_function("() => true")
    expect(page.locator("#runStatus")).to_contain_text("running")
    assert "check" not in job.asked[0]


def test_an_object_that_turned_is_checked_so(page, app):
    judged(app, measured(placed=0, cams=[]))
    job = Job(page, SCAN)
    progress(page, kind="again")
    expect(page.locator(".mp-ring")).to_have_count(0)  # no cameras to draw
    expect(page.locator("#mpNow .mp-big b, #mpNow .mp-big")).to_contain_text(["Film again", "The object turned"])
    fits(page, "did the object turn?")
    page.locator("[data-act=turned]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    run = job.asked[0]
    assert run["stages"] == ["sfm", "mvs", "clean", "texture"] and run["check"]["coverage"] == "turntable" and run["options"]["mask_sfm"] is True
