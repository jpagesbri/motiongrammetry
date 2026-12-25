"""A scan that was deleted, or whose upload was discarded, stays deleted, whatever was still using it: a request that
was under way could bring it back as an empty one, and its name was then taken."""

import threading

import pytest

from motiongrammetry.web import server as web_server
from motiongrammetry.workspace import Workspace
from test_upload_pieces import ask, video
from test_web import call, server  # noqa: F401  (server: the fixture)


def new_scan(base, app, how):
    """A scan, and the request that removes it."""
    if how == "delete":
        assert call(f"{base}/api/workspaces", "POST", {"name": "gone"})[0] == 201
        return lambda: call(f"{base}/api/workspaces/gone/delete", "POST", {"confirm": "gone"})
    assert call(f"{base}/api/workspaces", "POST", {"name": "gone", "upload": ask("a.mp4", video(5000))})[0] == 201
    up = app.uploads.get(app.ws("gone"))
    return lambda: call(f"{base}/api/workspaces/gone/upload/discard", "POST", {"id": up["id"]})


@pytest.mark.parametrize("how", ["delete", "discard"])
@pytest.mark.parametrize("what", ["state", "size", "preview", "scene"])
def test_a_slow_read_does_not_bring_a_deleted_scan_back(server, monkeypatch, how, what):  # noqa: F811
    """The read has seen that the scan is there; then the scan goes; then the read goes on."""
    base, app = server
    remove = new_scan(base, app, how)
    seen, removed, slow = threading.Event(), threading.Event(), []

    def workspace(*a, **kw):
        if slow:
            return Workspace(*a, **kw)
        slow.append(True)
        seen.set()
        assert removed.wait(10)
        return Workspace(*a, **kw)

    monkeypatch.setattr(web_server, "Workspace", workspace)
    answers = []
    read = threading.Thread(target=lambda: answers.append(call(f"{base}/api/workspaces/gone/{what}")[0]))
    read.start()
    assert seen.wait(10)
    assert remove()[0] == 200 and not (app.root / "gone").exists()
    removed.set()
    read.join(10)
    assert answers == [404]
    assert not (app.root / "gone").exists()
    assert call(f"{base}/api/workspaces", "POST", {"name": "gone"})[0] == 201  # the name is free


def test_what_is_made_from_a_scan_does_not_bring_it_back(server):  # noqa: F811
    """A picture or an export that was being made when the scan went."""
    base, app = server
    remove = new_scan(base, app, "delete")
    ws = app.ws("gone")
    assert remove()[0] == 200
    for make in (lambda: app._cached(ws, "x.jpg", [], lambda p: p.write_bytes(b"x")),
                 lambda: app.save_preview(ws, b"\xff\xd8"), lambda: app.set_meta(ws, video=None),
                 lambda: app._new_texture(ws, lambda dst: {}, None), lambda: ws.folder("mesh", "custom")):
        with pytest.raises(FileNotFoundError):
            make()
        assert not (app.root / "gone").exists()


@pytest.mark.parametrize("how", ["delete", "discard"])
def test_a_scan_that_is_written_to_while_it_goes_goes_whole(server, monkeypatch, how):  # noqa: F811
    """A picture lands in the cache just after the folder was listed: the folder is not empty any more."""
    base, app = server
    remove = new_scan(base, app, how)
    cache, rmdir, late = app.root / "gone/.ui/cache", web_server.os.rmdir, []
    cache.mkdir()

    def busy(path, *a, **kw):
        if len(late) < 2 and str(path).endswith("cache"):
            late.append(path)
            (cache / f"late{len(late)}.jpg").write_bytes(b"x")
        return rmdir(path, *a, **kw)

    monkeypatch.setattr("os.rmdir", busy)
    status, body = remove()
    assert status == 200, body
    assert late and not (app.root / "gone").exists()


def test_the_list_goes_on_when_a_scan_goes_while_it_is_read(server, monkeypatch):  # noqa: F811
    base, app = server
    remove = new_scan(base, app, "delete")
    call(f"{base}/api/workspaces", "POST", {"name": "other"})
    summary = app._summary

    def slow(ws):
        if ws.root.name == "gone":
            remove()
            raise FileNotFoundError("a file that was there")
        return summary(ws)

    monkeypatch.setattr(app, "_summary", slow)
    status, body = call(f"{base}/api/workspaces")
    assert status == 200 and [w["name"] for w in (body["workspaces"] if isinstance(body, dict) else body)] == ["other"]
