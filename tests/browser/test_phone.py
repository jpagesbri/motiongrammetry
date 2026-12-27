"""The phone layout (phone.js, phonescan.js, phone.css; #71), on an emulated phone: a touch screen, 360 and
412 px wide. The list of scans, New scan and its upload, a scan's three tabs, following and stopping a run,
what a failed or paused one asks, every option by hand, the windows, and turning the phone. No
reconstruction runs: the run requests are answered in the browser."""

import json
import os
import re

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from motiongrammetry import checks  # noqa: E402
from motiongrammetry.workspace import Workspace  # noqa: E402
from scan_fixture import EMPTY, KEYFRAMES, SCAN  # noqa: E402

SIZES = [(360, 740), (412, 915)]
ALL = ["frames", "mask", "sfm", "mvs", "clean", "texture"]


@pytest.fixture(params=SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def size(request):
    return request.param


@pytest.fixture()
def browser_context_args(browser_context_args, size):
    return {**browser_context_args, "viewport": {"width": size[0], "height": size[1]}, "is_mobile": True, "has_touch": True}



# What is wider than the screen, or too small for a finger. Links inside a sentence are not buttons.
MISFITS = """() => {
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 && getComputedStyle(e).visibility !== 'hidden'; };
  const name = (e) => `${e.tagName.toLowerCase()}#${e.id}.${e.className?.baseVal ?? e.className} "${(e.textContent || '').trim().slice(0, 30)}"`;
  const scroller = (e) => { while ((e = e.parentElement) && e !== document.body) if (/auto|scroll/.test(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth + 1) return true; return false; };
  const all = [...document.querySelectorAll('body *')].filter(seen);
  const wide = all.filter((e) => { const r = e.getBoundingClientRect(); return (r.right > innerWidth + 1 || r.left < -1) && !scroller(e) && !e.closest('svg') && !e.matches('.mp-bar-line > i'); });  // a bar's moving part is clipped by the bar
  const small = all.filter((e) => e.matches('button, a, input, select, summary, textarea') && !(e.matches('a') && e.closest('p, li, td, .pghint, .cap')) && getComputedStyle(e).opacity !== '0')
    .filter((e) => { const r = e.getBoundingClientRect(); return r.height < 43.5 || r.width < 43.5; });
  const zooms = all.filter((e) => e.matches('input:not([type=checkbox]):not([type=range]):not([type=file]), select, textarea') && parseFloat(getComputedStyle(e).fontSize) < 16);
  const d = document.scrollingElement;
  return { document: [d.scrollWidth - innerWidth, d.scrollHeight - innerHeight], wide: wide.map(name), small: small.map(name), zooms: zooms.map(name) };
}"""


def fits(page, where):
    m = page.evaluate(MISFITS)
    assert m == {"document": [0, 0], "wide": [], "small": [], "zooms": []}, f"{where}: {m}"


def home(page):
    page.goto("/")
    expect(page.locator(f"#mpCards [data-open={SCAN}]")).to_be_visible()


def progress(page, name=SCAN, kind=None, tab="progress"):
    """A scan's Progress, from the list, once it shows what the scan needs."""
    home(page)
    page.locator(f"[data-open={name}]").tap()
    expect(page.locator("#mpTitle")).to_have_text(name)
    page.locator(f"[data-tab='{tab}']").tap()
    if kind:
        expect(page.locator("#mpProgress")).to_have_attribute("data-now", kind)


def menu(page, label):
    page.locator("#mpMenu").tap()
    page.locator(".mp-sheet .mp-item", has_text=re.compile(rf"^\s*{label}")).tap()


@pytest.fixture()
def video(tmp_path):
    p = tmp_path / "clip.mp4"
    p.write_bytes(b"not really a video" * 1000)
    return p


def give_video(app, name=EMPTY):
    ui = app.root / name / ".ui"
    ui.mkdir(exist_ok=True)
    (ui / "clip.mp4").write_bytes(b"not really a video")
    (ui / "meta.json").write_text(json.dumps({"video": ".ui/clip.mp4"}))


def scans(app):
    return {w["name"]: w["video"] for w in json.loads(app.get("/api/workspaces"))}


class Job:
    """A scan's run, as the server would tell it: `snap` is what every question about it gets."""

    def __init__(self, page, name):
        self.snap, self.asked, self.cancelled = None, [], 0
        page.route(f"**/api/workspaces/{name}/job*", lambda r: r.fulfill(json=self.snap) if self.snap else r.continue_())
        page.route(f"**/api/workspaces/{name}/run", self._run)
        page.route(f"**/api/workspaces/{name}/cancel", self._cancel)

    def running(self, stages, now):
        k = stages.index(now)
        self.snap = {"status": "running", "current": now, "failure": None, "paused": None, "log": [], "next": 0,
                     "stages": {s: {"status": "ok" if i < k else "running" if i == k else "queued", "start": 1} for i, s in enumerate(stages)}}
        return self.snap

    def checking(self, now="frames"):
        self.snap = {**self.running(ALL, now), "checking": True, "capture": None}

    def _run(self, route):
        body = json.loads(route.request.post_data)
        self.asked.append(body)
        self.running(body["stages"], body["stages"][0])
        self.snap.update(checking=bool(body.get("check")), joining=bool(body.get("join")))  # as the next poll finds it too
        route.fulfill(json=self.snap)

    def _cancel(self, route):
        self.cancelled += 1
        now = self.snap["current"]
        self.snap = {**self.snap, "status": "cancelled", "current": None,
                     "failure": {"stage": now, "status": "cancelled", "diagnostics": [], "log": None}}
        route.fulfill(json=self.snap)


# ---------------------------------------------------------------- fits, everywhere
def test_every_page_and_window_fits(page, app):
    home(page)
    fits(page, "home")
    page.locator("#mpMenu").tap()
    fits(page, "home's menu")
    page.locator("[data-close]").tap()
    page.locator("#mpNewBtn").tap()
    fits(page, "new scan")
    page.locator("#mpBack").tap()
    page.locator(f"[data-open={SCAN}]").tap()
    expect(page.locator("#mpGrab")).to_be_visible()
    fits(page, "3D")
    page.locator("#mpGrab").tap()
    page.locator("#viewOptsTog").tap()
    fits(page, "3D with the panel open")
    page.locator("#mpGrab").tap()
    page.locator("[data-tab=photos]").tap()
    expect(page.locator("#fvPos")).to_contain_text(f"/ {KEYFRAMES}")
    fits(page, "Photos")
    page.locator("[data-tab=progress]").tap()
    fits(page, "Progress")
    page.locator("#mpMenu").tap()
    fits(page, "a scan's menu")
    page.locator("[data-close]").tap()
    for label, window, close in [("Export", ".ex-win", ".ex-x"), ("Duplicate", ".sc-win", ".sc-x"), ("Delete", ".sc-win", ".sc-x"),
                                 ("Help on this screen", ".ph-win", ".ph-x"), ("Edit the model", ".mp-sheet-in", "[data-close]")]:
        menu(page, label)
        expect(page.locator(window)).to_be_visible()
        page.locator(window).evaluate("(w) => Promise.all(w.getAnimations().map((a) => a.finished))")
        fits(page, label)
        box = page.locator(window).bounding_box()
        assert box["y"] >= 0 and abs(box["y"] + box["height"] - page.viewport_size["height"]) < 1, (label, box)
        page.locator(close).tap()
    for path in (f"/edit#{SCAN}", "/help", "/about"):
        page.goto(path)
        expect(page.locator("#mpBack")).to_be_visible()
        fits(page, path)


@pytest.mark.parametrize("mode", ["assisted", "manual"])
def test_every_step_unfolds_with_its_options_and_fits(page, app, mode):
    progress(page)
    page.locator(f"#modeTabs [data-value={mode}]").tap()
    if page.locator("#mpAll").get_attribute("open") is None:
        page.locator("#mpAll > summary").tap()
    rows = page.locator("#mpSteps [data-unfold]").evaluate_all("(r) => r.map((b) => b.dataset.unfold)")
    assert [r for r in rows if r in ALL] == ALL
    spec = json.loads(app.get("/api/options"))["options"]
    for row in rows:
        page.locator(f"[data-unfold={row}]").tap()
        slot = page.locator(f"[data-step={row}] .slot")
        expect(slot.locator("#asMain")).to_be_visible()
        expect(page.locator("#mpSteps .open")).to_have_count(1)
        page.locator("#asMain details:not([open]) > summary").evaluate_all("(d) => d.forEach((s) => s.click())")
        fits(page, f"{mode} {row}")
        if row in ALL:  # every option of the desktop's page is here
            have = set(slot.locator("[data-opt]").evaluate_all("(o) => o.map((x) => x.dataset.opt)"))
            assert {o["name"] for o in spec if row in o["stages"] and "*" not in o["stages"]} <= have, row
            expect(slot.locator("#asGo")).to_be_enabled()


def test_manual_runs_one_step_with_the_option_you_set(page, app):
    job = Job(page, SCAN)
    progress(page)
    page.locator("#modeTabs [data-value=manual]").tap()
    expect(page.locator("#mpAll")).to_have_attribute("open", "")
    page.locator("[data-unfold=mask]").tap()
    page.locator("#asMain [data-opt=mask_dilate]").fill("9")
    page.locator("#asMain [data-opt=mask_dilate]").blur()
    page.locator("#asGo").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "run")
    assert job.asked[0]["stages"] == ["mask"] and job.asked[0]["options"]["mask_dilate"] == 9


# ---------------------------------------------------------------- the bars stay on the screen
def bars_whole(page, bar, where):
    """The top bar and `bar` are whole on the screen, above the system's own bar, and nothing around them
    has scrolled, or can be scrolled by a script (as focusing a field, scrollIntoView or going back do)."""
    m = page.evaluate("""(bar) => {
      const box = (e) => { const r = e.getBoundingClientRect(); return [r.top, r.bottom]; }, moved = [];
      for (const e of [document.scrollingElement, ...document.querySelectorAll('body, .app, .work, .gpanes, .gpane, .mp-screen')]) {
        const was = e.scrollTop; e.scrollTop = 9999;
        if (was || e.scrollTop) moved.push(e.id || e.className || e.tagName);
        e.scrollTop = 0;
      }
      return { moved, top: box(document.querySelector('.mp-bar')), bar: box(document.querySelector(bar)), h: visualViewport.height,
        frame: box(document.querySelector('.app, body.paged')) };
    }""", bar)
    assert m["moved"] == [] and m["frame"] == [0, m["h"]], (where, m)
    assert m["top"][0] >= 0 and m["bar"][0] >= m["top"][1] and m["bar"][1] <= m["h"], (where, m)


@pytest.mark.parametrize("late", [False, True], ids=["", "dvh late"])
def test_the_bars_and_new_scan_stay_whole(page, app, size, late):
    if late:  # as if the browser's address bar were back and dvh still said the height without it
        def css(route):
            got = route.fetch()
            route.fulfill(response=got, body=got.text().replace("100dvh", "calc(100dvh + 56px)"))
        page.route(re.compile(r"/(phone|topbar)\.css$"), css)
    cdp = page.context.new_cdp_session(page)

    def everywhere(bar, where):
        for less in (0, 56, 300):  # the address bar out, in, and the keyboard open
            page.set_viewport_size({"width": size[0], "height": size[1] - less})
            page.wait_for_function("(h) => innerHeight === h", arg=size[1] - less)
            for inset in (0, 48):  # the system's navigation bar over the page
                cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"bottom": inset, "bottomMax": inset}})
                bars_whole(page, bar, (where, less, inset))
        cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {}})
        page.set_viewport_size({"width": size[0], "height": size[1]})

    home(page)
    everywhere("#mpNewBtn", "home")
    page.locator("#mpNewBtn").tap()
    page.locator("#mpName").focus()
    everywhere("#mpNew .mp-foot label:last-child", "new scan")
    page.locator("#mpNewErr").evaluate("(e) => { e.hidden = false; e.textContent = 'x '.repeat(900); e.scrollIntoView({ block: 'nearest' }); }")
    everywhere("#mpNew .mp-foot label:last-child", "new scan, scrolled to a message")
    page.go_back()
    page.locator(f"[data-open={SCAN}]").tap()
    page.locator("[data-tab='3d']").tap()
    everywhere("#mpTabs", "3D")
    page.locator("#mpGrab").tap()
    everywhere("#mpTabs", "3D, the panel open")
    page.locator("[data-tab=photos]").tap()
    everywhere("#mpTabs", "Photos")
    page.locator("[data-tab=progress]").tap()
    page.locator("#mpAll > summary").tap()
    page.locator("#mpSteps [data-unfold]").last.tap()  # scrolls to it
    everywhere("#mpTabs", "a step")
    menu(page, "Export")
    win = page.locator(".ex-win")
    expect(win).to_be_visible()
    win.evaluate("(w) => Promise.all(w.getAnimations().map((a) => a.finished))")
    b = win.bounding_box()
    assert b["y"] >= 0 and b["y"] + b["height"] <= size[1]
    page.locator(".ex-x").tap()
    page.go_back()
    everywhere("#mpNewBtn", "back at the list")
    page.goto("/help")
    expect(page.locator(".mp-bar")).to_be_visible()
    everywhere(".page", "help")


# ---------------------------------------------------------------- the list, and going back
def test_the_phone_opens_on_the_list_and_back_returns_to_it(page, app):
    page.add_init_script(f"localStorage.setItem('mg.scan', '{SCAN}')")  # the last scan is not reopened
    home(page)
    expect(page.locator("#mpTitle")).to_have_text("motiongrammetry")
    expect(page.locator("#mpBack")).to_be_hidden()
    expect(page.locator(".mp-bar .mark")).to_be_visible()  # the logo, where there is no way back
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("Ready")
    expect(page.locator(f"[data-open={EMPTY}] .st")).to_have_text("No video yet")
    page.locator(f"[data-open={SCAN}]").tap()  # finished: in 3D
    expect(page.locator("[data-tab='3d']")).to_have_attribute("aria-current", "")
    expect(page).to_have_url(re.compile(f"/#{SCAN}$"))
    expect(page.locator(".mp-bar .mark")).to_be_hidden()
    page.locator("[data-tab=photos]").tap()
    page.go_back()  # the tabs are not steps back
    expect(page.locator("#mpCards")).to_be_visible()
    page.locator(f"[data-open={EMPTY}]").tap()  # not finished: its progress
    expect(page.locator("[data-tab=progress]")).to_have_attribute("aria-current", "")
    expect(page.locator("#mpNow h2")).to_have_text("No video yet")
    page.locator("[data-tab='3d']").tap()
    expect(page.locator("#mpEmpty")).to_contain_text("Nothing in 3D yet")
    page.locator("[data-tab=photos]").tap()
    expect(page.locator("#mpEmpty")).to_contain_text("No pictures yet")
    page.locator("#mpBack").tap()
    expect(page.locator("#mpCards")).to_be_visible()
    page.go_forward()
    expect(page.locator("#mpTitle")).to_have_text(EMPTY)


def test_a_link_to_a_scan_has_the_list_behind_it_and_back_closes_a_window_first(page, app):
    page.goto(f"/#{SCAN}")
    expect(page.locator("#mpTitle")).to_have_text(SCAN)
    menu(page, "Duplicate")
    expect(page.locator(".sc-win")).to_be_visible()
    page.go_back()
    expect(page.locator(".sc-win")).to_be_hidden()
    expect(page.locator("#mpTitle")).to_have_text(SCAN)
    page.reload()
    expect(page.locator("#mpTitle")).to_have_text(SCAN)
    page.go_back()
    expect(page.locator("#mpCards")).to_be_visible()


def test_help_and_about_lead_back(page, app):
    home(page)
    for label in ("Help", "About"):
        menu(page, label)
        expect(page.locator("#mpTitle")).to_have_text(label)
        page.locator("#mpBack").tap()
        expect(page.locator("#mpCards")).to_be_visible()


@pytest.mark.console_error(r"status of 404")  # the page can ask about the scan once more, just as it goes
def test_deleting_a_scan_goes_to_the_list(page, app):
    progress(page, EMPTY)
    menu(page, "Delete")
    page.locator("#scDelConfirm").fill(EMPTY)
    page.locator("#scDelGo").tap()
    expect(page.locator("#mpCards")).to_be_visible()
    expect(page.locator(f"[data-open={EMPTY}]")).to_have_count(0)
    assert EMPTY not in scans(app)


def test_scan_names_and_messages_are_text(page, app):
    evil = '<img src=x onerror="window.hacked=1">'
    listed = json.loads(app.get("/api/workspaces"))
    listed[0].update(name=evil, preview=None)
    page.route("**/api/workspaces", lambda r: r.fulfill(json=listed) if r.request.method == "GET" else r.continue_())
    page.goto("/")
    expect(page.locator("#mpCards b", has_text="onerror")).to_have_text(evil)
    assert page.evaluate("window.hacked") is None


# ---------------------------------------------------------------- New scan and the upload
def test_new_scan_uploads_the_video_then_starts_by_itself(page, app, video):
    job = Job(page, "my-toy-2")
    (app.root / "my-toy" / ".ui").mkdir(parents=True)  # the name is taken: the new one gets a number
    home(page)
    page.locator("#mpNewBtn").tap()
    expect(page.locator(".mp-tip")).to_have_count(3)
    film = page.locator("#mpFilm")
    assert (film.get_attribute("accept"), film.get_attribute("capture")) == ("video/*", "environment")
    assert page.locator("#mpFile").get_attribute("capture") is None
    page.locator("#mpName").fill("my toy!")
    held = []
    page.route("**/upload?*", lambda r: held.append(r))
    film.set_input_files(video)
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "upload")
    expect(page.locator("#mpTitle")).to_have_text("my-toy-2")
    expect(page.locator("#mpUpN")).to_have_text("Keep this page open until the upload ends.")
    fits(page, "uploading")
    page.locator("[data-choice=figure]").tap()
    page.locator("[data-choice=turntable]").tap()
    expect(page.locator(".mp-chips [aria-pressed=true]")).to_have_count(2)
    assert page.evaluate("dispatchEvent(new Event('beforeunload', { cancelable: true }))") is False  # leaving asks first
    job.checking()
    held[0].continue_()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    assert page.evaluate("dispatchEvent(new Event('beforeunload', { cancelable: true }))") is True
    assert scans(app)["my-toy-2"].endswith("/my-toy-2/.ui/clip.mp4") and job.asked == []  # the computer started it


def test_a_video_that_does_not_fit_creates_nothing_and_says_so(page, app, tmp_path):
    huge = tmp_path / "huge.mp4"
    huge.touch()
    os.truncate(huge, 8_795_000_000_000)
    before = scans(app)
    home(page)
    page.locator("#mpNewBtn").tap()
    page.locator("#mpName").fill("big")
    page.locator("#mpFile").set_input_files(huge)
    expect(page.locator("#mpNewErr")).to_contain_text("not enough disk space")
    expect(page.locator("[data-again]")).to_be_visible()
    expect(page.locator("#mpName")).to_have_value("big")
    fits(page, "refused")
    assert scans(app) == before


@pytest.mark.console_error(r"status of 507")  # the refusal
def test_an_upload_refused_after_all_goes_back_to_new_scan(page, app, video):
    Job(page, "later").checking()
    page.route("**/api/workspaces", lambda r: r.fulfill(status=507, json={"error": "not enough disk space: just now"})
               if r.request.method == "POST" else r.continue_())
    before = scans(app)
    home(page)
    page.locator("#mpNewBtn").tap()
    page.locator("#mpName").fill("later")
    page.locator("#mpFile").set_input_files(video)
    expect(page.locator("#mpNewErr")).to_contain_text("not enough disk space: just now")
    expect(page.locator("#mpName")).to_have_value("later")
    assert scans(app) == before
    page.unroute("**/api/workspaces")
    page.locator("[data-again]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "check")
    assert scans(app)["later"]


def test_film_again_replaces_the_video_and_a_video_that_fails_says_so(page, app, video):
    ws = Workspace(app.root / SCAN)
    give_video(app, SCAN)
    old = ws.output_mtime("frames") - 100
    os.utime(app.root / SCAN / ".ui" / "clip.mp4", (old, old))
    progress(page, kind="ready")
    menu(page, "Film again")
    expect(page.locator(".mp-sheet")).to_contain_text("Until then, nothing changes.")
    page.locator("[data-button='0']").tap()
    expect(page.locator("#mpTitle")).to_have_text("Film again")
    expect(page.locator("#mpNameBox")).to_be_hidden()
    page.locator("#mpFile").set_input_files(video)  # its few bytes are no video: the run that the computer starts can't read it
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "failed", timeout=30_000)
    expect(page.locator("#mpNow")).to_contain_text("Video can't be read")
    page.locator("#mpBack").tap()
    expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("Pick keyframes: did not finish")


# ---------------------------------------------------------------- a run
def test_following_and_stopping_a_run(page, app):
    give_video(app)
    job = Job(page, EMPTY)
    progress(page, EMPTY, "start")
    page.locator("[data-act=go]").tap()
    expect(page.locator("#mpRunT")).to_have_text("Pick keyframes")
    expect(page.locator("#mpRunD")).to_have_text("Keeping the sharpest pictures from your video.")
    job.running(ALL, "mvs")
    expect(page.locator("#mpRunT")).to_have_text("Build the raw mesh")
    expect(page.locator("#mpRunL")).to_contain_text("Step 4 of 6")
    page.locator("#mpAll > summary").tap()
    expect(page.locator("[data-step=mvs]")).to_have_attribute("data-state", "run")
    expect(page.locator("[data-step=clean]")).to_have_attribute("data-state", "queued")
    fits(page, "running")
    page.locator("#mpStopBox button").tap()
    expect(page.locator(".mp-sheet h2")).to_have_text("Stop this run?")
    page.locator("[data-close]").tap()  # Keep going
    assert job.cancelled == 0
    page.locator("#mpStopBox button").tap()
    page.locator(".mp-sheet .danger").tap()
    expect(page.locator("#mpNow h2")).to_have_text("Stopped")
    expect(page.locator("[data-act=go]")).to_have_text("Carry on")
    assert job.cancelled == 1


def test_a_failed_step_says_why_and_how_to_go_on(page, app):
    give_video(app)
    job = Job(page, EMPTY)
    d = {"level": "error", "code": "too-few-registered", "message": "only 7 of 60 keyframes registered", "hint": "film slower"}
    job.snap = {"status": "failed", "current": None, "paused": None, "log": [], "next": 0,
                "stages": {"frames": {"status": "ok"}, "mask": {"status": "ok"}, "sfm": {"status": "failed", "diagnostics": [d]}},
                "failure": {"stage": "sfm", "status": "failed", "diagnostics": [d], "log": None}}
    progress(page, EMPTY, "failed")
    expect(page.locator("#mpNow h2")).to_have_text("Place the cameras did not finish")
    expect(page.locator("#mpResult .note")).to_have_count(1)
    page.locator("#mpResult summary").tap()
    expect(page.locator("#mpResult")).to_contain_text("only 7 of 60 keyframes registered")
    fits(page, "failed")
    page.locator("[data-act=step]").tap()
    expect(page.locator("[data-step=sfm] #asGo")).to_be_visible()


@pytest.mark.parametrize("after_restart", [False, True], ids=["paused", "after a restart"])
def test_a_step_that_stopped_to_ask_shows_its_choices(page, app, after_restart):
    broken = {"ok": False, "checked": True, "collapsed": False, "jumps": [{"from": 3, "to": 4, "ratio": 711.8}], "jump_count": 1, "far": [], "far_count": 0}
    diags = [d.as_dict() for d in checks.camera_path_diags(broken)]
    ws = Workspace(app.root / SCAN)
    ws.record("sfm", {**ws.load_manifest().get("sfm", {}), "frames": KEYFRAMES, "registered": KEYFRAMES, "points3D": 200,
                      "mean_reproj_error_px": 0.7, "camera_path": broken})
    ws.record_diagnostics("sfm", diags)
    job, held = Job(page, SCAN), ["mvs", "clean", "texture"]
    if after_restart:  # the server no longer knows it paused: the scan, stopped after the cameras, still says it
        for f in ("mvs/scene_mesh.ply", "mesh/mesh_clean.ply", "mesh/textured.ply"):
            (ws.root / f).unlink(missing_ok=True)
        for s in held:
            (ws.root / ".stamps" / s).unlink(missing_ok=True)
        (ws.root / "logs").mkdir(exist_ok=True)
        (ws.root / "logs" / "history.jsonl").write_text(json.dumps({"stage": "sfm", "status": "warning", "started": 1, "duration": 9}) + "\n")
        home(page)
        expect(page.locator(f"[data-open={SCAN}] .st")).to_have_text("Place the cameras: needs a look")
    else:
        job.snap = {"status": "paused", "current": None, "failure": None, "log": [], "next": 0,
                    "stages": {"sfm": {"status": "warning", "diagnostics": diags}, **{s: {"status": "skipped"} for s in held}},
                    "paused": {"stage": "sfm", "codes": ["camera-path-jump"], "skipped": held}}
    progress(page, kind="ask")
    expect(page.locator("#mpNow h2")).to_have_text("It needs your answer")
    note = page.locator("#mpResult #asPlain")
    expect(note.locator(".note-title")).to_have_text("Camera path broken")
    expect(note.locator(":scope > .btns button")).to_have_text(["Thorough solver", "Continue", "Stop", "View path"])
    fits(page, "asking")
    note.locator("[data-viewpath]").tap()
    expect(page.locator("#pathView")).to_be_visible()
    fits(page, "the camera path")
    page.locator("#cpvClose").tap()
    note.locator("#cpContinue").tap()
    expect(note.locator(".note-confirm")).to_contain_text("Likely misplaced or doubled parts.")
    note.locator("[data-nc=yes]").tap()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "run")
    assert job.asked[0]["stages"] == held


def test_a_finished_scan_shows_its_picture_and_leads_to_3d_export_and_placing(page, app):
    progress(page, kind="ready")
    expect(page.locator("#mpNow h2")).to_have_text("Your model is ready")
    page.locator("[data-act=export]").tap()
    expect(page.locator(".ex-win")).to_be_visible()
    page.locator(".ex-x").tap()
    page.locator("[data-act='3d']").tap()
    expect(page.locator("#view canvas").first).to_be_visible()
    expect(page.locator("#mpPanelIn")).to_be_hidden()  # folded: one line over the model
    page.locator("[data-tab=progress]").tap()
    if page.locator("[data-act=place]").count():
        page.locator("[data-act=place]").tap()
        expect(page.locator("[data-step=place] #view canvas").first).to_be_visible()
        fits(page, "placing the model")
        page.locator("[data-tab='3d']").tap()  # the one 3D view goes back to its tab
        expect(page.locator("#pv3d #view canvas").first).to_be_visible()


# ---------------------------------------------------------------- Edit, and turning the phone
def test_edit_is_a_note_and_loads_no_model_until_the_window_is_wide(page, app):
    asked = []
    page.on("request", lambda r: asked.append(r.url))
    page.goto(f"/edit#{SCAN}")
    expect(page.locator("#phoneNote")).to_contain_text("Sculpting and painting need a bigger screen.")
    expect(page.locator("#mpTitle")).to_have_text("Edit")
    page.wait_for_load_state("networkidle")
    assert not [u for u in asked if "/state" in u or "/model" in u or "/mesh" in u.replace("sculpt-mesh", "").replace("three-mesh", "")], asked
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator("#phoneNote")).to_be_hidden()
    expect(page.locator("#status")).to_contain_text("faces")
    page.set_viewport_size({"width": 390, "height": 760})
    page.locator("#phoneNote a").tap()
    expect(page.locator("#mpTitle")).to_have_text(SCAN)


def test_the_picture_of_the_model_keeps_its_place_while_it_loads(page, app, size):
    """It is made again when the scan opens: what is under it must not jump away from the finger."""
    page.route("**/preview.jpg*", lambda r: None)  # held
    progress(page, kind="ready")
    expect(page.locator("#mpNow [data-act='3d']")).to_be_visible()  # Progress is on screen
    picture = "document.querySelector('#mpNow .mp-pic')"  # read in one go: it is replaced when it is made again
    loaded, height = page.evaluate(f"[{picture}.naturalWidth > 0, {picture}.getBoundingClientRect().height]")
    assert not loaded and height > 100
    page.unroute("**/preview.jpg*")  # lets the ones held go on
    page.wait_for_function(f"{picture}.naturalWidth > 0")
    assert page.evaluate(f"{picture}.getBoundingClientRect().height") == height


def test_turning_the_phone_keeps_the_place(page, app, size):
    progress(page)
    page.locator("#modeTabs [data-value=manual]").tap()
    page.locator("[data-unfold=mvs]").tap()
    page.set_viewport_size({"width": size[1], "height": size[0]})
    expect(page.locator(".mp-bar")).to_be_visible()  # a phone held sideways is still a phone
    expect(page.locator("[data-step=mvs] #asGo")).to_be_visible()
    fits(page, "sideways: a step")
    for tab in ("3d", "photos"):
        page.locator(f"[data-tab='{tab}']").tap()
        fits(page, f"sideways: {tab}")
    page.locator("#mpBack").tap()
    fits(page, "sideways: home")


def test_crossing_to_a_wide_window_and_back_keeps_the_scan_and_the_step(page, app, size):
    progress(page)
    page.locator("#modeTabs [data-value=manual]").tap()
    page.locator("[data-unfold=mask]").tap()
    page.locator("#asMain [data-opt=mask_dilate]").fill("9")
    page.locator("#asMain [data-opt=mask_dilate]").blur()
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator(".mp-bar")).to_be_hidden()
    expect(page.locator("#topScanName")).to_have_text(SCAN)
    expect(page.locator(".runbody #stepPage #asMain h3")).to_contain_text("Find the subject")
    expect(page.locator(".runbar #runBtn")).to_be_visible()
    expect(page.locator("#asMain [data-opt=mask_dilate]")).to_have_value("9")
    assert page.locator("[id^=mp]").evaluate_all("(e) => e.filter((x) => x.offsetParent).length") == 0
    page.set_viewport_size({"width": size[0], "height": size[1]})
    expect(page.locator("[data-step=mask] #asMain")).to_be_visible()
    expect(page.locator("#asMain [data-opt=mask_dilate]")).to_have_value("9")
