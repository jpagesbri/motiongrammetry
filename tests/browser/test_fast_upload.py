"""Original or Fast (#96), on a phone and on a computer: what is sent, what the scan says about it, and an upload that is
stopped, cancelled or can't be prepared. Making the video smaller is stood in for (`Smaller`), since the tests' Chromium has no
H.264; the last test does it for real, where Chrome is installed. The sound's rules are in tests/js/soundless.test.mjs."""

import json
import os
import random
import re
import shutil
import subprocess
import time

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

from playwright.sync_api import expect  # noqa: E402

from scan_fixture import EMPTY, SCAN  # noqa: E402
from test_phone import fits, give_video, home, menu, progress  # noqa: E402
from ui import network, open_page  # noqa: E402

SMALL, SLOW = 3_000_000, 1_000_000
CONFLICT = pytest.mark.console_error(r"status of 409")  # the refusal an upload that starts over begins with

CAN = "if (globalThis.VideoEncoder) VideoEncoder.isConfigSupported = async (c) => ({ supported: true, config: c });"
SMALLER = """
let salt = 0;
export async function makeSmaller(file, open, { signal, ready, progress }) {
  const t = window.T ??= { runs: 0 };
  t.runs++;
  if (t.why) throw Object.assign(new Error('no'), { why: t.why });
  await ready({ seconds: 5, bytes: %d });
  const w = (await open()).getWriter();
  progress(0.4);
  if (t.breaks) { await w.write({ type: 'write', position: 0, data: new Uint8Array(1000) }); await w.close(); throw new Error('the encoder gave up'); }
  await new Promise((go, stop) => { t.go = go; if (!t.hold) go(); signal.addEventListener('abort', () => { w.close(); stop(signal.reason); }); });
  const b = new Uint8Array(%d).fill(7); crypto.getRandomValues(b.subarray(0, 60000));  // made again, it has other bytes
  await w.write({ type: 'write', position: 0, data: b });
  await w.close();
}
""" % (SMALL, SMALL)
KEPT = """async () => { const out = [];
  try { for await (const [n, h] of (await (await navigator.storage.getDirectory()).getDirectoryHandle('uploads')).entries()) out.push((await h.getFile()).size); } catch {}
  return out; }"""


@pytest.fixture(params=["phone", "desktop"])
def screen(request):
    return request.param


@pytest.fixture()
def browser_context_args(browser_context_args, request):
    if (request.getfixturevalue("screen") if "screen" in request.fixturenames else "phone") == "desktop":
        return {**browser_context_args, "viewport": {"width": 1280, "height": 800}}
    return {**browser_context_args, "viewport": {"width": 360, "height": 740}, "is_mobile": True, "has_touch": True}


@pytest.fixture()
def smaller(page):
    page.add_init_script(CAN)
    page.route("**/smaller.js", lambda r: r.fulfill(content_type="text/javascript", body=SMALLER))
    page.on("dialog", lambda d: d.accept())  # leaving while something is being prepared or sent
    return lambda **t: page.evaluate("(t) => { window.T = { runs: 0, ...t }; }", t)


@pytest.fixture()
def video(tmp_path):
    p = tmp_path / "walk.mov"
    p.write_bytes(random.Random(1).randbytes(6_000_000))
    return p


def until(page, condition):
    end = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < end, "timed out"
        page.evaluate("new Promise((go) => setTimeout(go, 20))")  # not a sleep: the page's requests are answered meanwhile


def there(app, name="walk"):
    p = app.root / name / ".ui" / "upload.part"
    return p.stat().st_size if p.exists() else 0


def summary(app, name="walk"):
    return next((w for w in json.loads(app.get("/api/workspaces")) if w["name"] == name), None)


def new(page, screen, video, fast=True, name="walk"):
    if screen == "phone":
        page.locator("#mpNewBtn").tap()
        page.locator("#mpName").fill(name)
        if fast:
            page.locator("#mpWay label", has_text="Fast").tap()
        page.locator("#mpFile").set_input_files(video)
    else:
        page.locator("#topScanName").click()
        page.locator(".sc-new").click()
        page.locator("#scNewName").fill(name)
        if fast:
            page.locator("#scWay label", has_text="Fast").click()
        page.locator("#scUpload").set_input_files(video)


def first(page, screen):
    home(page) if screen == "phone" else open_page(page, "scan")


def making(page, screen):
    if screen == "phone":
        expect(page.locator("#mpMaking h2")).to_have_text("Making the video smaller")
        expect(page.locator("#mpMaking [data-t]")).to_have_text("40% · about 3 MB instead of 6 MB")
    else:
        expect(page.locator("#scSays")).to_have_text("Making the video smaller: about 3 MB instead of 6 MB. Keep this page open.")


def uploaded(page, app, name="walk"):
    until(page, lambda: (w := summary(app, name)) and w["video"] and not w["upload"])


# ---------------------------------------------------------------- the choice
def test_original_is_selected_and_needs_no_extra_step(page, app, screen, smaller, video):
    first(page, screen)
    new(page, screen, video, fast=False)
    uploaded(page, app)
    assert (app.root / "walk/.ui/walk.mov").read_bytes() == video.read_bytes()
    assert summary(app)["videos"][0]["version"] is None and "video_version" not in json.loads((app.root / "walk/.ui/meta.json").read_text())
    assert page.evaluate("window.T") is None  # nothing was prepared


def test_fast_is_never_remembered(page, app, smaller, video):
    home(page)
    page.locator("#mpNewBtn").tap()
    expect(page.locator("#mpWay input[value=original]")).to_be_checked()
    page.locator("#mpWay label", has_text="Fast").tap()
    fits(page, "New scan, Fast")
    page.locator("#mpBack").tap()
    page.locator("#mpNewBtn").tap()
    expect(page.locator("#mpWay input[value=original]")).to_be_checked()


def test_fast_says_why_it_cannot_be_chosen(page, app, screen):
    page.add_init_script("delete globalThis.VideoEncoder;")
    first(page, screen)
    if screen == "phone":
        page.locator("#mpNewBtn").tap()
    else:
        page.locator("#topScanName").click()
        page.locator(".sc-new").click()
    way = page.locator("#mpWay" if screen == "phone" else "#scWay")
    expect(way.locator("input[value=fast]")).to_be_disabled()
    expect(way).to_contain_text("This browser can't make a video smaller.")
    expect(way.locator("input[value=original]")).to_be_checked()


# ---------------------------------------------------------------- Fast
def test_fast_sends_the_small_file_and_the_scan_says_so(page, app, screen, smaller, video):
    first(page, screen)
    smaller(hold=True)
    new(page, screen, video)
    making(page, screen)
    assert summary(app) is None  # the scan begins with its upload
    if screen == "phone":
        fits(page, "making the video smaller")
        page.locator("#mpBack").tap()
        expect(page.locator("[data-making]")).to_contain_text("Making the video smaller · 40%")
        fits(page, "the list, making the video smaller")
        page.locator("[data-making]").tap()
        making(page, screen)
    page.evaluate("T.go()")
    uploaded(page, app)
    stored = app.root / "walk/.ui/walk.mp4"
    assert stored.stat().st_size == SMALL and summary(app)["videos"][0]["version"] == "fast"
    until(page, lambda: page.evaluate(KEPT) == [])
    if screen == "phone":
        expect(page.locator("#mpVideoIs")).to_have_text("walk.mp4 · Fast version")
        fits(page, "a Fast version")
    else:
        page.goto("/?open=assist&step=start#walk")
        expect(page.locator(".as-advice.ok")).to_contain_text("walk.mp4 · Fast version")


def test_a_reload_while_preparing_leaves_no_scan(page, app, screen, smaller, video):
    first(page, screen)
    before = app.get("/api/workspaces")
    smaller(hold=True)
    new(page, screen, video)
    making(page, screen)
    page.reload()
    first(page, screen)
    assert app.get("/api/workspaces") == before and page.evaluate(KEPT) in ([], [0])


def test_a_stopped_fast_upload_goes_on_with_the_kept_file(page, app, smaller, video, tmp_path):
    home(page)
    network(page, up=SLOW)
    new(page, "phone", video)
    until(page, lambda: there(app) > 300_000)
    page.reload()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "lost")
    expect(page.locator("#mpNow")).to_contain_text("walk.mov (Fast version, 3 MB)")  # the name to look for is the original's
    had = there(app)
    network(page, up=-1)
    (tmp_path / "b").mkdir()
    other = tmp_path / "b" / "walk.mov"
    other.write_bytes(random.Random(2).randbytes(6_000_000))
    page.locator("#mpAgain").set_input_files(other)
    expect(page.locator(".mp-sheet h2")).to_have_text("That is another video")
    assert page.evaluate("window.T") is None  # said before a minute was spent on it
    page.locator("[data-close]").tap()
    with page.expect_request("**/upload?*") as sent:
        page.locator("#mpAgain").set_input_files(video)
    assert int(sent.value.url.split("offset=")[1]) == had
    uploaded(page, app)
    assert page.evaluate("window.T") is None
    until(page, lambda: page.evaluate(KEPT) == [])


@CONFLICT
def test_when_the_kept_file_is_gone_it_is_made_again_and_starts_over(page, app, smaller, video):
    give_video(app)
    old = (app.root / EMPTY / ".ui/clip.mp4").read_bytes()
    progress(page, EMPTY, "start")
    menu(page, "Film again")
    page.locator("[data-button='0']").tap()
    page.locator("#mpWay label", has_text="Fast").tap()
    network(page, up=SLOW)
    page.locator("#mpFile").set_input_files(video)
    until(page, lambda: there(app, EMPTY) > 300_000)
    page.reload()
    expect(page.locator("#mpProgress")).to_have_attribute("data-now", "lost")
    page.evaluate("async () => (await navigator.storage.getDirectory()).removeEntry('uploads', { recursive: true })")
    assert (app.root / EMPTY / ".ui/clip.mp4").read_bytes() == old
    network(page, up=-1)
    page.locator("#mpAgain").set_input_files(video)
    until(page, lambda: (summary(app, EMPTY)["video"] or "").endswith("walk.mp4"))  # it still replaces, as it was asked to
    assert (app.root / EMPTY / ".ui/walk.mp4").stat().st_size == SMALL and not (app.root / EMPTY / ".ui/clip.mp4").exists()


# ---------------------------------------------------------------- cancelling
def test_cancelled_while_preparing_nothing_is_left(page, app, screen, smaller, video):
    first(page, screen)
    before = app.get("/api/workspaces")
    smaller(hold=True)
    new(page, screen, video)
    making(page, screen)
    if screen == "phone":
        page.locator("[data-cancel-up]").tap()
        expect(page.locator("#mpPick")).to_be_visible()
        expect(page.locator("#mpWay input[value=original]")).to_be_checked()
    else:
        page.locator("#scStop").click()
        expect(page.locator("#scErr")).to_have_text("Cancelled.")
    assert app.get("/api/workspaces") == before and page.evaluate(KEPT) == []


@pytest.mark.parametrize("fast", [True, False], ids=["fast", "original"])
def test_cancelled_while_sending_takes_what_had_arrived(page, app, screen, smaller, video, fast):
    first(page, screen)
    network(page, up=SLOW)
    new(page, screen, video, fast)
    until(page, lambda: there(app) > 300_000)
    if screen == "phone":
        page.locator("#mpNow [data-act=cancelup]").tap()
        expect(page.locator(".mp-sheet")).to_contain_text("walk was made for this video, so it goes too.")
        fits(page, "cancelling")
        page.locator(".mp-sheet [data-button='0']").tap()
        expect(page.locator(f"[data-open={SCAN}]")).to_be_visible()
    else:
        page.locator("#scStop").click()
        expect(page.locator("#scErr")).to_have_text("Cancelled.")
    assert summary(app) is None and not (app.root / "walk").exists() and page.evaluate(KEPT) == []


def test_discarding_removes_the_kept_file(page, app, smaller, video):
    home(page)
    network(page, up=SLOW)
    new(page, "phone", video)
    until(page, lambda: there(app) > 300_000)
    page.reload()
    assert page.evaluate(KEPT) == [SMALL]
    page.locator("[data-act=discard]").tap()
    page.locator(".mp-sheet [data-button='0']").tap()
    expect(page.locator(f"[data-open={SCAN}]")).to_be_visible()
    assert summary(app) is None and page.evaluate(KEPT) == []


# ---------------------------------------------------------------- it can't be prepared
@pytest.mark.parametrize("fault, says", [({"breaks": True}, "This device couldn't make the video smaller."), ({"why": "hdr"}, "This is an HDR video"),
                                         ({"why": "space"}, "not enough free space on this device")], ids=["breaks", "hdr", "space"])
def test_the_original_goes_and_the_page_says_so(page, app, screen, smaller, video, fault, says):
    first(page, screen)
    smaller(**fault)
    new(page, screen, video)
    uploaded(page, app)
    said = page.locator("#mpSaid" if screen == "phone" else "#scanModal")
    expect(said).to_contain_text(says)
    expect(said).to_contain_text("The original is sent instead.")
    if screen == "phone":
        fits(page, "the original went")
    assert (app.root / "walk/.ui/walk.mov").read_bytes() == video.read_bytes()
    assert summary(app)["videos"][0]["version"] is None and page.evaluate(KEPT) == []


def test_after_the_page_was_hidden_it_tries_again(page, app, smaller, video):
    page.route("**/prepare.js", lambda r: r.fulfill(response=(a := r.fetch()), body=a.text().replace("STUCK = 30000", "STUCK = 2000")))
    home(page)
    smaller(hold=True)
    page.evaluate("Object.defineProperty(document, 'hidden', { configurable: true, get: () => !!window.HID })")
    new(page, "phone", video)
    making(page, "phone")
    page.evaluate("() => { HID = true; document.dispatchEvent(new Event('visibilitychange')); T.hold = false; }")  # the phone took the decoder away
    page.evaluate("() => { HID = false; document.dispatchEvent(new Event('visibilitychange')); }")
    making(page, "phone")  # nothing moves any more
    uploaded(page, app)
    assert page.evaluate("T.runs") == 2 and summary(app)["videos"][0]["version"] == "fast"


# ---------------------------------------------------------------- for real
def test_in_chrome_the_small_video_is_the_same_film(playwright, app, tmp_path):
    """Its times, its rotation, its colours, without sound; and the original's upload keeps every picture."""
    from playwright.sync_api import Error

    import cv2
    import numpy as np

    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg to make a film")
    try:
        chrome = playwright.chromium.launch(channel="chrome")
    except Error:
        pytest.skip("needs Google Chrome: the tests' Chromium has no H.264")
    flat, film = tmp_path / "flat.mp4", tmp_path / "film.mp4"
    made = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=60:d=2", "-f", "lavfi", "-i", "sine=d=2", "-c:v", "libx264", "-b:v", "30M", "-minrate", "30M",
                           "-maxrate", "30M", "-bufsize", "30M", "-x264-params", "nal-hrd=cbr", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-vf", "scale=out_color_matrix=bt709", "-c:a", "aac", str(flat)], capture_output=True)
    if made.returncode:
        chrome.close()
        pytest.skip("this ffmpeg can't make H.264")
    subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(flat), "-c", "copy", str(film)], check=True)

    def pictures(path):
        cap, out = cv2.VideoCapture(str(path)), []
        while (got := cap.read())[0]:
            out.append((cap.get(cv2.CAP_PROP_POS_MSEC), cv2.resize(got[1], (270, 480), interpolation=cv2.INTER_AREA).astype(float)))
        return out

    try:
        page = chrome.new_context(base_url=app.url, viewport={"width": 1280, "height": 800}).new_page()
        open_page(page, "scan")
        for name, fast in (("whole", False), ("fast", True)):
            new(page, "desktop", film, fast, name)
            uploaded(page, app, name)
    finally:
        chrome.close()
    whole, fast = app.root / "whole/.ui/film.mp4", app.root / "fast/.ui/film.mp4"
    hashes = [subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, check=True).stdout for p in (film, whole)]
    assert hashes[0] == hashes[1] and len(hashes[0].splitlines()) > 120
    assert os.path.getsize(whole) == os.path.getsize(film) and whole.read_bytes() != film.read_bytes()
    assert summary(app, "fast")["videos"][0]["version"] == "fast" and os.path.getsize(fast) < os.path.getsize(film) / 2
    streams = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(fast)], capture_output=True, check=True).stdout)["streams"]
    assert [(s["codec_name"], s["width"], s["height"]) for s in streams] == [("h264", 720, 1280)]
    a, b = pictures(film), pictures(fast)
    assert len(a) == 120 and len(b) == 60
    for k, (t, picture) in enumerate(b):
        assert abs(a[2 * k][0] - t) < 1 and np.abs(a[2 * k][1] - picture).mean() < 4, k
    assert np.abs(np.mean([p - a[2 * k][1] for k, (_, p) in enumerate(b)], axis=(0, 1, 2))).max() < 2
