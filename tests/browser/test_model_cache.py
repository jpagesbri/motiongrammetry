"""An unchanged model is not downloaded again when a page opens it again (#70), and a changed one always
is. Read from Chromium's own network events, which tell a 304 from the kept copy it is answered with."""

import time

import pytest

pytest.importorskip("playwright", reason="needs Playwright: uv pip install -e '.[dev]'")

import trimesh  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

from scan_fixture import SCAN  # noqa: E402
from ui import editor_ready, faces, open_page  # noqa: E402


@pytest.fixture()
def models(page):
    """What came over the network for each model and point cloud: [(file, status, bytes)], in order."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("Network.enable")
    names, status, done = {}, {}, []
    cdp.on("Network.requestWillBeSent", lambda e: names.update({e["requestId"]: e["request"]["url"].split("/")[-1]})
           if "/mesh/" in e["request"]["url"] or "/points/" in e["request"]["url"] else None)
    cdp.on("Network.responseReceivedExtraInfo", lambda e: status.update({e["requestId"]: e["statusCode"]}))
    cdp.on("Network.loadingFinished", lambda e: e["requestId"] in names and done.append((e["requestId"], e["encodedDataLength"])))

    def take():
        page.evaluate("1")  # the events so far have arrived
        out = [(names[i], status.get(i), n) for i, n in done]
        done.clear()
        return out
    return take


def change_mesh(app, name="mesh_clean.ply"):
    """Another mesh in its place, as a re-run of clean leaves: fewer triangles."""
    p = app.root / SCAN / "mesh" / name
    trimesh.creation.icosphere(subdivisions=2).export(str(p))  # 320


def preview_shown(page, tris):
    page.locator('[data-layer="clean"]').wait_for(state="attached")
    if not page.locator('[data-layer="clean"]').is_checked():
        page.locator('[data-layer="clean"]').check()
    expect(page.locator('[data-count="clean"]')).to_have_text(tris)
    expect(page.locator("#loading")).to_be_hidden()


def test_the_preview_downloads_a_model_once_and_again_when_it_changed(page, app, models):
    page.goto(f"/?tab=preview#{SCAN}")
    preview_shown(page, "6.9k")
    first = {f: (s, n) for f, s, n in models()}
    assert {"clean.glb", "textured.glb", "sparse"} <= set(first) and all(s == 200 for s, _ in first.values())
    size = first["clean.glb"][1]
    assert size > 50_000

    page.reload()
    preview_shown(page, "6.9k")
    again = {f: (s, n) for f, s, n in models()}
    assert set(again) == set(first) and all(s == 304 and n < 1000 for s, n in again.values()), again

    change_mesh(app)
    page.reload()
    preview_shown(page, "320")
    changed = {f: (s, n) for f, s, n in models()}
    assert changed["clean.glb"][0] == 200 and changed["textured.glb"][0] == 304


def test_the_editor_downloads_a_model_once_and_shows_what_was_saved(page, app, models):
    open_page(page, "edit")
    before = faces(page)
    assert [(f, s) for f, s, _ in models()] == [("clean.glb", 200)]
    page.reload()
    editor_ready(page)
    (name, status, sent), = models()
    assert (name, status) == ("clean.glb", 304) and sent < 1000 and faces(page) == before
    change_mesh(app)
    page.reload()
    editor_ready(page)
    assert models()[0][1] == 200 and faces(page) == 320


def asked(page, held, n):
    end = time.monotonic() + 15
    while len(held) < n:
        assert time.monotonic() < end, f"the page asked for the model {len(held)} times, not {n}"
        page.evaluate("1")  # lets the route handlers run


def test_a_model_that_changes_while_the_old_one_is_on_its_way_is_loaded_again(page, app):
    """Both loads have the same URL: the second must not get the first one's answer (three.js's own loader
    joins them)."""
    page.goto(f"/#{SCAN}")
    expect(page.locator("#topStatus")).to_be_attached()
    page.wait_for_function("document.querySelector('[data-layer=textured]')?.checked && document.querySelector('#loading').style.display === 'none'")
    # a slow download of the old model, held back until the new one was asked for
    held = []
    page.route("**/mesh/clean.glb", lambda r: held.append((r, r.fetch())))
    page.locator('[data-layer="clean"]').dispatch_event("click")
    page.wait_for_function("document.querySelector('#loading').textContent.includes('clean')")
    asked(page, held, 1)
    change_mesh(app)
    page.locator('[data-layer="clean"]').dispatch_event("click")
    page.locator('[data-layer="clean"]').dispatch_event("click")
    asked(page, held, 2)
    for route, answer in held:
        route.fulfill(response=answer)
    expect(page.locator('[data-count="clean"]')).to_have_text("320")


def test_the_count_of_a_model_chosen_while_the_scene_loads_stays(page, app):
    """The list of layers is drawn again once all is in, and dropped the triangles of the models."""
    held = []
    page.route("**/mesh/textured.glb", lambda r: held.append(r))
    page.goto(f"/?tab=preview#{SCAN}")
    asked(page, held, 1)
    page.locator('[data-layer="clean"]').check()
    count = page.locator('[data-count="clean"]')
    expect(count).to_have_text("6.9k")
    held[0].continue_()
    expect(page.locator('[data-count="textured"]')).not_to_have_text("")
    expect(page.locator("#loading")).to_be_hidden()
    expect(count).to_have_text("6.9k")
