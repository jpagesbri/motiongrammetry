"""An upload that stops goes on (#70), on a phone and on a computer: the connection drops, the app stops, the page
is loaded again, another tab takes it over. In each the video that ends up in the scan is compared byte by byte.
And discarding one, and removing only a scan's video."""

import json
import os
import random
import time

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from motiongrammetry.workspace import Workspace  # noqa: E402
from scan_fixture import EMPTY, SCAN  # noqa: E402
from test_phone import fits, give_video, home, menu, progress, scans  # noqa: E402
from ui import network, open_page  # noqa: E402

LOST = pytest.mark.console_error(r"ERR_(INTERNET_DISCONNECTED|CONNECTION_REFUSED|CONNECTION_RESET|FAILED|EMPTY_RESPONSE|NETWORK_CHANGED)")
CONFLICT = pytest.mark.console_error(r"status of (404|409)|ERR_CONNECTION_RESET")  # the refusals these tests make
SIZE, SLOW, FAST = 6_000_000, 1_500_000, -1


@pytest.fixture(params=["phone", "desktop"])
def screen(request):
    return request.param


@pytest.fixture()
def browser_context_args(browser_context_args, request):
    screen = request.getfixturevalue("screen") if "screen" in request.fixturenames else "desktop" if "desktop" in request.node.name else "phone"
    if screen == "desktop":
        return {**browser_context_args, "viewport": {"width": 1280, "height": 800}}
    return {**browser_context_args, "viewport": {"width": 360, "height": 740}, "is_mobile": True, "has_touch": True}


@pytest.fixture()
def video(tmp_path):
    p = tmp_path / "walk.mp4"
    p.write_bytes(random.Random(1).randbytes(SIZE))
    return p


@pytest.fixture()
def other(tmp_path):
    (tmp_path / "b").mkdir()
    p = tmp_path / "b" / "walk.mp4"  # the same name and size
    p.write_bytes(random.Random(2).randbytes(SIZE))
    return p


def begin(page, app, screen, video, name="walk"):
    """New scan with this video, on a slow connection, until some of it is on the computer."""
    if screen == "phone":
        home(page)
        page.locator("#mpNewBtn").tap()
        page.locator("#mpName").fill(name)
        network(page, up=SLOW)
        page.locator("#mpFile").set_input_files(video)
        expect(page.locator("#mpProgress")).to_have_attribute("data-now", "upload")
    else:
        open_page(page, "scan")
        page.locator("#topScanName").click()
        page.locator(".sc-new").click()
        page.locator("#scNewName").fill(name)
        network(page, up=SLOW)
        page.locator("#scUpload").set_input_files(video)
        expect(page.locator("#scSays")).to_have_text("Keep this page open until the upload ends.")
    some_is_there(app, name)


def stored(app, name="walk"):
    p = app.root / name / ".ui" / "upload.part"
    return p.stat().st_size if p.exists() else 0


def some_is_there(app, name="walk", more=0):
    until(lambda: stored(app, name) > more + 200_000)
    assert stored(app, name) < SIZE


def until(condition):
    end = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def has(app, video, name="walk"):
    assert (app.root / name / ".ui" / "walk.mp4").read_bytes() == video.read_bytes()
    assert not {"upload.part", "upload.json", "clip.mp4"} & set(os.listdir(app.root / name / ".ui"))


def waiting(page, screen):
    if screen == "phone":
        expect(page.locator("#mpUpH")).to_have_text("Waiting for the connection")
        expect(page.locator("#mpUpN")).to_contain_text("It goes on by itself")
    else:
        expect(page.locator("#scSays")).to_contain_text("Waiting for the connection")


def uploaded(page, screen):
    if screen == "phone":
        expect(page.locator("#mpProgress")).to_have_attribute("data-now", "failed")  # it started by itself; these bytes are no video
    else:
        expect(page.locator("#topScanName")).to_have_text("walk")
        expect(page.locator("#asUse")).to_be_visible()


# ---------------------------------------------------------------- it goes on by itself
@LOST
def test_offline_and_back(page, app, screen, video):
    begin(page, app, screen, video)
    network(page, offline=True)
    waiting(page, screen)
    if screen == "phone":
        fits(page, "waiting")
    before = stored(app)
    network(page, up=FAST)
    uploaded(page, screen)
    assert before > 0
    has(app, video)


@LOST
def test_the_app_stops_and_starts_again(page, app, screen, video):
    begin(page, app, screen, video)
    app.kill()
    waiting(page, screen)
    before = stored(app)
    network(page, up=FAST)
    app.start()
    uploaded(page, screen)
    assert before > 0
    has(app, video)


@LOST
def test_after_a_long_time_it_stops_and_try_again_continues(page, app, screen, video):
    """15 minutes of waiting, on the page's own clock."""
    page.clock.install()
    begin(page, app, screen, video)
    network(page, offline=True)
    waiting(page, screen)
    again = page.locator("[data-act=again]" if screen == "phone" else "#scAgain button")
    for _ in range(60):
        page.clock.run_for(30_000)
        if again.is_visible():
            break
    expect(again).to_be_visible()
    expect(page.locator("#mpNow" if screen == "phone" else "#scErr")).to_contain_text("The connection was lost, and did not come back.")
    if screen == "phone":
        fits(page, "stopped")
    network(page, up=FAST)
    page.clock.resume()
    again.click()
    uploaded(page, screen)
    has(app, video)


@LOST
def test_a_question_that_nobody_answers_is_asked_again(page, app, screen, video):
    """A connection can die without the browser being told: 15 seconds, not minutes."""
    page.clock.install()
    begin(page, app, screen, video)
    network(page, offline=True)
    waiting(page, screen)
    asked = []
    page.route("**/upload", lambda r: r.continue_() if asked else asked.append(1))  # the first one: no answer at all
    network(page, up=FAST)
    for _ in range(40):
        page.clock.run_for(1000)
        page.wait_for_timeout(50)
        if asked:
            break
    waiting(page, screen)
    page.clock.run_for(20_000)
    uploaded(page, screen)
    has(app, video)


# ---------------------------------------------------------------- the page was closed


@LOST
@CONFLICT
def test_after_a_reload_the_same_video_continues_on_a_phone(page, app, video, other):
    page.on("dialog", lambda d: d.accept())
    begin(page, app, "phone", video)
    page.goto("/")
    expect(page.locator("[data-open=walk] .st")).to_have_text("Upload stopped at " + f"{100 * stored(app) // SIZE}%")
    network(page, up=FAST)
    before = stored(app)
    page.locator("[data-open=walk]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "lost")
    expect(page.locator("#mpNow")).to_contain_text("walk.mp4 (6 MB). Choose the same video again and it goes on from there. What has arrived is kept for 7 days.")
    fits(page, "stopped, after a reload")
    page.locator("#mpAgain").set_input_files(other)  # as big, and of the same name
    expect(page.locator(".mp-sheet")).to_contain_text("That is another video")
    fits(page, "another video")
    page.locator(".mp-sheet [data-close]").tap()
    assert stored(app) == before
    page.locator("#mpAgain").set_input_files(video)
    uploaded(page, "phone")
    has(app, video)


@LOST
@CONFLICT
def test_another_video_can_be_sent_instead_on_a_phone(page, app, video, other):
    page.on("dialog", lambda d: d.accept())
    begin(page, app, "phone", video)
    page.goto("/")
    page.locator("[data-open=walk]").tap()
    network(page, up=FAST)
    page.locator("[data-act=film]").tap()
    page.locator("#mpFile").set_input_files(other)
    page.locator(".mp-sheet button", has_text="Send this one instead").tap()
    uploaded(page, "phone")
    has(app, other)


@LOST
@CONFLICT
def test_after_a_reload_the_same_video_continues_on_desktop(page, app, video, other):
    page.on("dialog", lambda d: d.accept())
    begin(page, app, "desktop", video)
    page.goto("/about")  # closed
    page.goto("/#walk")
    network(page, up=FAST)
    expect(page.locator("#asStopped")).to_contain_text("walk: Upload stopped at ")
    expect(page.locator("#asStopped")).to_contain_text("What has arrived is kept for 7 days.")

    def choose(button, file):
        with page.expect_file_chooser() as chooser:
            button.click()
        chooser.value.set_files(file)
    choose(page.locator("#asResume"), other)
    expect(page.locator("#toast")).to_contain_text("this is not the video whose upload stopped here: that one is walk.mp4 (6 MB)")
    page.locator("#topScanName").click()
    expect(page.locator('.sc-row[data-row="walk"]')).to_contain_text("Upload stopped at ")
    page.locator('.sc-more[data-more="walk"]').click()
    choose(page.get_by_role("menuitem", name="Continue the upload ("), video)
    expect(page.locator("#asStopped")).to_have_count(0)
    uploaded(page, "desktop")
    has(app, video)


# ---------------------------------------------------------------- two tabs
@LOST
@CONFLICT
def test_the_upload_goes_on_in_another_tab_and_the_first_one_says_so(page, context, app, video):
    begin(page, app, "phone", video)
    two = context.new_page()
    two.goto("/#walk")
    expect(two.locator("#mpProgress")).to_have_attribute("data-now", "elsewhere")  # still coming from the first
    expect(two.locator("#mpNow")).to_contain_text("another page or device")
    fits(two, "uploading elsewhere")
    network(page, offline=True)
    waiting(page, "phone")
    expect(two.locator("#mpProgress")).to_have_attribute("data-now", "lost")
    network(two, up=SLOW)
    before = stored(app)
    two.locator("#mpAgain").set_input_files(video)
    some_is_there(app, more=before)
    network(page, up=FAST)
    expect(page.locator(".mp-sheet")).to_contain_text("continued from another page or device")
    network(two, up=FAST)
    uploaded(two, "phone")
    page.locator(".mp-sheet [data-close]").tap()
    uploaded(page, "phone")
    has(app, video)


# ---------------------------------------------------------------- discard, and what was removed
@LOST
def test_discard_asks_and_takes_the_empty_scan_too(page, app, screen, video):
    page.on("dialog", lambda d: d.accept())
    begin(page, app, screen, video)
    page.goto("/about")  # closed
    page.goto("/#walk")
    if screen == "phone":
        page.locator("[data-act=discard]").tap()
        window, go = page.locator(".mp-sheet"), page.locator(".mp-sheet [data-button='0']")
    else:
        page.locator("#asDiscard").click()
        window, go = page.locator("#scanModal"), page.locator("#scDisGo")
    expect(window).to_contain_text("walk was made for this upload and holds nothing else, so it goes too.")
    if screen == "phone":
        fits(page, "discard")
    assert (app.root / "walk").exists()
    go.click()
    if screen == "phone":
        expect(page.locator("#mpTitle")).to_have_text("motiongrammetry")
    else:
        expect(page.locator("#topScanName")).to_have_text(SCAN)
    assert "walk" not in scans(app) and not (app.root / "walk").exists()


@LOST
def test_discarding_a_replacement_keeps_the_scan_as_it_was(page, app, video):
    page.on("dialog", lambda d: d.accept())
    ws = Workspace(app.root / SCAN)
    give_video(app, SCAN)
    old = ws.output_mtime("frames") - 100
    os.utime(app.root / SCAN / ".ui/clip.mp4", (old, old))
    progress(page, kind="ready")
    menu(page, "Film again")
    page.locator("[data-button='0']").tap()
    network(page, up=SLOW)
    page.locator("#mpFile").set_input_files(video)
    some_is_there(app, SCAN)
    page.goto("/")
    page.locator(f"[data-open={SCAN}]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "lost")
    expect(page.locator("#mpNow")).to_contain_text("The video it had is still there.")
    expect(page.locator("#mpAll")).to_be_visible()  # its results are still at hand
    menu(page, "Discard the upload")
    expect(page.locator(".mp-sheet")).to_contain_text(f"Everything else in {SCAN} stays.")
    page.locator("[data-button='0']").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "ready")
    assert (app.root / SCAN / ".ui/clip.mp4").read_bytes() == b"not really a video" and stored(app, SCAN) == 0


def test_a_scan_whose_pieces_were_removed_says_so(page, app, screen):
    (app.root / EMPTY / ".ui/meta.json").write_text(json.dumps({"upload_removed": {"name": "walk.mp4", "size": 9, "offset": 4}}))
    says = "The upload of walk.mp4 was never finished, so what had arrived was removed."
    if screen == "phone":
        home(page)
        expect(page.locator(f"[data-open={EMPTY}] .st")).to_have_text("No video: its upload was never finished")
        page.locator(f"[data-open={EMPTY}]").tap()
        expect(page.locator("#mpNow")).to_contain_text(says)
        fits(page, "removed")
    else:
        open_page(page, "scan", EMPTY)
        expect(page.locator("#asMain")).to_contain_text(says)


# ---------------------------------------------------------------- removing only the video
def test_removing_the_video_keeps_the_results_and_film_again_works(page, app, screen, video):
    ws = Workspace(app.root / SCAN)
    give_video(app, SCAN)
    clip = app.root / SCAN / ".ui/clip.mp4"
    clip.write_bytes(bytes(3_000_000))
    os.utime(clip, (ws.output_mtime("frames") - 100,) * 2)
    if screen == "phone":
        progress(page, kind="ready")
        page.locator("#mpMenu").tap()
        expect(page.locator(".mp-item", has_text="Remove the video")).to_contain_text("3 MB")
        fits(page, "the menu")
        page.locator(".mp-item", has_text="Remove the video").tap()
        window, go = page.locator(".mp-sheet"), page.locator(".mp-sheet [data-button='0']")
    else:
        open_page(page, "scan")
        page.locator("#topScanName").click()
        page.locator(f'.sc-more[data-more="{SCAN}"]').click()
        page.get_by_role("menuitem", name="Remove the video… (3 MB)").click()
        window, go = page.locator("#scanModal"), page.locator("#scVidGo")
    expect(window).to_contain_text("clip.mp4 is 3 MB of the 3 MB this scan holds.")
    expect(window).to_contain_text("What you lose: making the keyframes again")
    if screen == "phone":
        fits(page, "remove the video")
    assert clip.exists()
    go.click()
    expect(window).to_be_hidden()
    until(lambda: not clip.exists())
    s = json.loads(app.get(f"/api/workspaces/{SCAN}/state"))
    assert s["stale"] == [] and all(s["done"][k] for k in ("frames", "mask", "sfm", "clean", "texture"))
    if screen == "desktop":
        page.locator('[data-page="frames"]').first.click()
        expect(page.locator("#asNoVideo")).to_contain_text("This step needs a video")
        expect(page.locator("#asGo")).to_be_disabled()
        return
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "ready")
    page.locator("#mpAll > summary").tap()
    page.locator("[data-unfold=frames]").tap()
    expect(page.locator("#asNoVideo")).to_contain_text("⋮ → Film it")
    fits(page, "the first step without a video")
    menu(page, "Film it")
    page.locator("#mpFile").set_input_files(video)
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "failed")  # it started by itself; these bytes are no video
    has(app, video, SCAN)


def test_a_duplicates_video_is_said_to_free_nothing_and_stays_on_desktop(page, app):
    give_video(app, SCAN)
    os.utime(app.root / SCAN / ".ui/clip.mp4", (1, 1))
    ui = app.root / EMPTY / ".ui"
    os.link(app.root / SCAN / ".ui/clip.mp4", ui / "clip.mp4")
    (ui / "meta.json").write_text(json.dumps({"video": ".ui/clip.mp4"}))
    open_page(page, "scan")
    page.locator("#topScanName").click()
    page.locator(f'.sc-more[data-more="{EMPTY}"]').click()
    expect(page.get_by_role("menuitem", name="Remove the video…")).to_be_disabled()  # no keyframes yet
    page.locator(f'.sc-more[data-more="{SCAN}"]').click()
    page.get_by_role("menuitem", name="Remove the video…").click()
    expect(page.locator("#scVidInfo")).to_contain_text(f"Removing it frees nothing now: {EMPTY} has the same video, and keeps it.")
    page.locator("#scVidGo").click()
    expect(page.locator("#scanModal")).to_be_hidden()
    assert scans(app)[SCAN] is None and (ui / "clip.mp4").read_bytes() == b"not really a video"


# ---------------------------------------------------------------- when the page can be closed
def test_a_run_goes_on_when_its_page_is_closed_on_desktop(page, app, tmp_path):
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    clip = app.root / EMPTY / ".ui/clip.mp4"
    out = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 30, (320, 240))
    rnd = np.random.default_rng(0)
    scene = cv2.resize(rnd.integers(0, 255, (60, 160, 3), np.uint8), (1280, 480), interpolation=cv2.INTER_CUBIC)
    for i in range(240):
        out.write(scene[100:340, 3 * i:3 * i + 320])
    out.release()
    (clip.parent / "meta.json").write_text(json.dumps({"video": ".ui/clip.mp4"}))
    page.add_init_script(f"localStorage.setItem('mg.mode.{EMPTY}', 'manual')")
    open_page(page, "scan", EMPTY)
    page.locator('[data-page="frames"]').first.click()
    with page.expect_response(f"**/{EMPTY}/run") as started:
        page.locator("#asGo").click()
    assert started.value.ok
    expect(page.locator("#asMain")).to_contain_text("closing this page, does not stop it")
    page.close()  # nothing asks: it can be closed
    job = lambda: json.loads(app.get(f"/api/workspaces/{EMPTY}/job"))  # noqa: E731
    end = time.monotonic() + 60
    while job()["status"] == "running":
        assert time.monotonic() < end
        time.sleep(0.2)
    assert job()["stages"]["frames"]["status"] in ("ok", "warning"), job()["log"][-5:]
    assert Workspace(app.root / EMPTY).frame_paths()
