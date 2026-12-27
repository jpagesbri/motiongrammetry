"""Another video for a scan (#74), on a phone and on the computer: filming just the side that is missing, what the
pages say while it joins and when it does not, and the list of a scan's videos. No reconstruction runs; what the
server does with one is in test_videos.py."""

import json
import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from motiongrammetry.workspace import Workspace  # noqa: E402
from scan_fixture import KEYFRAMES, SCAN  # noqa: E402
from test_phone import ALL, Job, browser_context_args, fits, home, menu, progress, size, video  # noqa: E402, F401
from test_phone_capture import FAST, SIDE, judged  # noqa: E402
from test_resume import until  # noqa: E402


def added(app, state="in", name=SCAN):
    """The scan with a second video: part of it, not tried yet, or one that does not join."""
    ws = Workspace(app.root / name)
    (ws.root / ".ui" / "side.mp4").write_bytes(b"also not a video")
    meta = json.loads((ws.root / ".ui" / "meta.json").read_text())
    (ws.root / ".ui" / "meta.json").write_text(json.dumps({**meta, "added": [{"number": 2, "name": "side.mp4", "file": ".ui/side.mp4", "state": state}]}))
    if state == "in":
        first = sorted(p.name for p in ws.frames.glob("*.jpg"))
        for d, end in ((ws.frames, ".jpg"), (ws.masks, ".jpg.png")):
            src = next(p for p in sorted(d.iterdir()))
            for i in range(5):
                (d / f"video02_{i:05d}{end}").write_bytes(src.read_bytes())
        ws.record("frames", {"keyframes": len(first) + 5, "videos": [{"number": 1, "keyframes": len(first)}, {"number": 2, "keyframes": 5}]})
        for s in ("frames", "mask", "sfm", "mvs", "clean", "texture"):
            if (ws.root / ".stamps" / s).exists():
                ws.stamp(s)
    return ws


def upload_of(page):
    """The requests that start an upload."""
    out = []
    page.on("request", lambda r: out.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/upload") else None)
    return out


# ---------------------------------------------------------------- on the phone
def test_a_missing_side_is_filmed_on_its_own_and_added(page, app, video):
    judged(app, SIDE)
    asked, job = upload_of(page), Job(page, SCAN)
    progress(page, kind="gap")
    page.locator("[data-act=fill]").tap()
    expect(page.locator("#mpTitle")).to_have_text("Film this side")
    expect(page.locator("#mpNew")).to_contain_text("Start and end where you already filmed")
    expect(page.locator("#mpNew .mp-ring")).to_contain_text("missing")  # the side it is about
    expect(page.locator("#mpNew")).to_contain_text("What you have stays as it is until the two join")
    fits(page, "film this side")
    page.reload()  # the page was closed meanwhile
    expect(page.locator("#mpNew .mp-ring")).to_contain_text("missing")
    job.checking()
    job.snap["joining"] = True
    page.locator("#mpFile").set_input_files(video)
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    expect(page.locator("#mpNow h2")).to_have_text("Checking your new video")
    expect(page.locator("#mpNow")).to_contain_text("whether it joins what you had")
    fits(page, "checking the new video")
    assert asked[0]["add"] is True and asked[0]["replace"] is False and asked[0]["then"]["stages"] == ALL and asked[0]["then"]["check"]
    meta = json.loads((app.root / SCAN / ".ui" / "meta.json").read_text())
    assert meta["video"].endswith("clip.mp4") and [e["name"] for e in meta["added"]] == ["clip-2.mp4"] or meta["added"][0]["state"] == "new"


def test_a_capture_with_other_faults_is_filmed_again_as_a_whole(page, app):
    judged(app, FAST)
    progress(page, kind="again")
    expect(page.locator("[data-act=fill]")).to_have_count(0)


def test_one_that_does_not_join_says_what_to_do_and_the_scan_is_there(page, app):
    judged(app, SIDE)
    added(app, "apart")
    home(page)
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("Needs you: the new video doesn't join")
    fits(page, "the list, a video that does not join")
    progress(page, kind="apart")
    expect(page.locator("#mpNow")).to_contain_text("Your scan is as it was.")
    expect(page.locator("#mpNow .mp-big")).to_have_text(["Film that side again", "Go on without it"])
    fits(page, "does not join")
    page.locator("[data-act=fill]").tap()
    expect(page.locator("#mpTitle")).to_have_text("Film this side")
    page.locator("#mpBack").tap()
    page.locator("[data-act=leave]").tap()
    expect(page.locator(".mp-sheet")).to_contain_text("It never became part of the scan")
    fits(page, "leaving it out")
    page.locator(".mp-sheet [data-button='0']").tap()
    expect(page.locator("#mpNow h2")).to_have_text("A side is missing")
    assert not (app.root / SCAN / ".ui" / "side.mp4").exists() and len(list((app.root / SCAN / "frames").iterdir())) == KEYFRAMES


def test_one_that_was_not_tried_can_be(page, app):
    judged(app, SIDE)
    added(app, "new")
    job = Job(page, SCAN)
    home(page)
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("New video: not added yet")
    progress(page, kind="added")
    fits(page, "not added yet")
    page.locator("[data-act=join]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    assert job.asked[0]["join"] is True and job.asked[0]["stages"] == ALL and job.asked[0]["check"]


def test_the_menu_adds_a_video_and_lists_them(page, app):
    judged(app, SIDE)
    added(app)
    progress(page)
    menu(page, "Videos")
    expect(page.locator(".mp-sheet .mp-item")).to_have_count(2)
    expect(page.locator(".mp-sheet")).to_contain_text("5 pictures")
    fits(page, "the videos")
    page.locator(".mp-sheet .mp-item", has_text="side.mp4").tap()
    expect(page.locator(".mp-sheet")).to_contain_text("side.mp4 and its 5 pictures leave the scan")
    fits(page, "taking one out")
    page.locator(".mp-sheet [data-button='0']").tap()
    page.wait_for_function("(n) => fetch(`/api/workspaces/${n}/state`).then((r) => r.json()).then((s) => s.videos.length === 1)", arg=SCAN)
    until(lambda: len(list((app.root / SCAN / "frames").iterdir())) == KEYFRAMES)  # its pictures go just after it leaves the list
    page.reload()
    page.locator("#mpMenu").tap()
    expect(page.locator(".mp-sheet .mp-item", has_text=re.compile(r"^\s*Videos"))).to_have_count(0)  # one video: as ever
    page.locator("[data-close]").tap()
    menu(page, "Add a video")
    expect(page.locator("#mpTitle")).to_have_text("Add a video")
    fits(page, "add a video")


# ---------------------------------------------------------------- on the computer
@pytest.fixture()
def desk(page):
    page.set_viewport_size({"width": 1280, "height": 800})
    return page


def scan_menu(page, label):
    page.locator("#topScanName").click()
    page.locator(f'.sc-more[data-more="{SCAN}"]').click()
    page.get_by_role("menuitem", name=label).click()


def test_on_the_computer_a_video_is_added_from_the_menu(desk, app, video):
    judged(app, SIDE)
    asked = upload_of(desk)
    desk.goto(f"/#{SCAN}")
    with desk.expect_file_chooser() as chooser:
        scan_menu(desk, "Add a video")
    chooser.value.set_files(video)
    expect(desk.locator("#repTitle")).to_have_text("Add the video")
    expect(desk.locator("#repText")).to_contain_text("If not, nothing changes")
    with desk.expect_request("**/upload?*"):
        desk.locator("#repGo").click()
    assert asked[0]["add"] is True and asked[0]["then"]["stages"] == ALL[:3]


def test_on_the_computer_the_start_page_says_what_became_of_it(desk, app):
    judged(app, SIDE)
    added(app, "apart")
    job = Job(desk, SCAN)
    desk.goto(f"/?open=assist&step=start#{SCAN}")
    expect(desk.locator("#asExtra")).to_contain_text("side.mp4 doesn't join the others")
    desk.locator("#asLeave").click()
    desk.locator("[data-out='2']").click()
    expect(desk.locator("#scOutText")).to_contain_text("It never became part of the scan")
    desk.locator("[data-cancel]").first.click()
    desk.locator("#asJoin").click()
    expect(desk.locator("#runStatus")).to_contain_text("running")
    assert job.asked[0]["join"] is True and job.asked[0]["stages"] == ALL[:3]
