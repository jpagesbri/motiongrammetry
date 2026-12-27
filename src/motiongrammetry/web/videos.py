"""The further videos of a scan: each fills a side that the others miss (#74).

The first video is the scan's ``video``, as always. The others are the entries of ``added`` in its meta.json:
``{"number": 2, "name", "file": its path in the scan or None once removed, "state"}``, and "version" if it was sent as another
than the original (uploads.py; the first video's is ``video_version``). A scan with one video has no
such entry, and nothing here changes anything for it. The state is

  new     it is on the computer, and was not tried yet (or the run that tried it was stopped)
  in      its keyframes are part of the scan (video02_*.jpg: frames.py)
  apart   it was tried, and does not join the others: none of its pictures are in the scan

At most one is not "in": another upload replaces it.

**Joining one never risks what the scan has.** The first three steps run in a folder of their own, ``.ui/joining``: a
workspace with the scan's keyframes and masks (hard links) where the new video's are added and the cameras of all of them
placed. Only if they join (sfm.joined) do its keyframes, masks and cameras take the place of the scan's, by renames that go
on where they stopped if the app is killed in between. In any other case the folder goes, and the scan is as it was.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from pathlib import Path

from ..frames import MOST_VIDEOS, by_video, per_video, summed
from ..workspace import Workspace

log = logging.getLogger(__name__)

JOINING, SWAP = "joining", "swap.json"  # in .ui/, and in that folder once its result is to be the scan's
CAPTURE = "capture.json"  # in .ui/: the capture check's verdict (server.App.capture)
DIRS = ("frames", "masks", "colmap", "dense")
STEPS = ("frames", "mask", "sfm")
LEFT = 3600  # s: a folder nobody has written into for this long was left by an app that was killed


class Videos:
    def __init__(self, app):
        self.app = app

    # ---- which there are --------------------------------------------------------------------
    def added(self, ws: Workspace) -> list[dict]:
        return self.app.meta(ws).get("added") or []

    def _save(self, ws: Workspace, entries: list[dict]) -> None:
        self.app.set_meta(ws, added=sorted(entries, key=lambda e: e["number"]))

    @staticmethod
    def file(ws: Workspace, entry: dict) -> Path | None:
        p = ws.root / entry["file"] if entry.get("file") else None
        return p if p and p.is_file() else None

    def joined(self, ws: Workspace) -> list[dict]:
        return [e for e in self.added(ws) if e["state"] == "in"]

    def waiting(self, ws: Workspace) -> dict | None:
        """The added video that is not part of the scan (yet)."""
        return next((e for e in self.added(ws) if e["state"] != "in"), None)

    def listed(self, ws: Workspace) -> list[dict]:
        """Every video for the pages, the first one first: its name, size (None: not stored in the scan), pictures, state."""
        meta, made = self.app.meta(ws), {p["number"]: p.get("keyframes") or 0 for p in per_video(ws.load_manifest().get("frames"))}
        name, own = meta.get("video") or meta.get("video_removed"), self.app.own_video(ws)
        out = [{"number": 1, "name": Path(name).name, "size": own.stat().st_size if own else None, "gone": not meta.get("video"),
                "pictures": made.get(1, 0), "state": "in", "version": meta.get("video_version")}] if name else []
        for e in self.added(ws):
            p = self.file(ws, e)
            out.append({"number": e["number"], "name": e["name"], "size": p.stat().st_size if p else None, "gone": p is None,
                        "pictures": made.get(e["number"], 0) if e["state"] == "in" else 0, "state": e["state"], "version": e.get("version")})
        return out

    def to_read(self, ws: Workspace, video: str | None) -> str | dict | None:
        """What the keyframes step reads: the video, or all of them. One that was removed keeps its keyframes."""
        more = self.joined(ws)
        return {1: video, **{e["number"]: str(p) if (p := self.file(ws, e)) else None for e in more}} if more else video

    # ---- another one ------------------------------------------------------------------------
    def may_add(self, ws: Workspace) -> None:
        self.app._not_running(ws)
        done = self.app.stage_status(ws)
        if not (done["frames"] and done["sfm"]) or self.app.new_video(ws):
            raise RuntimeError("another video can be added once the cameras of the first one are placed")
        if len(self.joined(ws)) + 2 > MOST_VIDEOS:
            raise RuntimeError(f"a scan can have up to {MOST_VIDEOS} videos")

    def take(self, ws: Workspace, path: Path, version: str | None = None, **meta) -> None:
        """An upload ended: ``path`` is there to be added, instead of one that waited."""
        old, more = self.waiting(ws), self.joined(ws)
        number = next(n for n in range(2, MOST_VIDEOS + 2) if n not in {e["number"] for e in more})
        entry = {"number": number, "name": path.name, "file": str(path.relative_to(ws.root)), "state": "new",
                 **({"version": version} if version else {})}
        self.app.set_meta(ws, added=sorted([*more, entry], key=lambda e: e["number"]), **meta)
        if old and (p := self.file(ws, old)):
            p.unlink(missing_ok=True)

    def take_out(self, ws: Workspace, number: int) -> dict:
        """Remove an added video, and its keyframes and masks if it is part of the scan: the cameras have to be placed again."""
        with self.app.video_lock:
            entry = next((e for e in self.added(ws) if e["number"] == number), None)
            if not entry:
                raise ValueError("this scan has no such video any more")
            self.app._not_running(ws)
            path = self.file(ws, entry)
            masked = "mask" not in ws.stale_stages() and ws.has_masks()
            self._save(ws, [e for e in self.added(ws) if e["number"] != number])
            if entry["state"] == "in":
                (ws.root / ".ui" / CAPTURE).unlink(missing_ok=True)  # it was about all of them
                for name in by_video([p.name for p in ws.frame_paths()]).get(number, []):
                    (ws.frames / name).unlink(missing_ok=True)
                    ws.mask_for(name).unlink(missing_ok=True)
                m = ws.load_manifest()
                ws.record("frames", summed([p for p in per_video(m.get("frames")) if p["number"] != number]))
                if m.get("mask"):
                    ws.record("mask", {**m["mask"], "frames": len(ws.frame_paths())})
                ws.stamp("frames")
                if masked:  # the ones left are still right
                    ws.stamp("mask")
            if path:
                path.unlink(missing_ok=True)
        log.info("scan %s: took out its video %s", ws.root.name, entry["name"])
        return entry

    # ---- joining ----------------------------------------------------------------------------
    @staticmethod
    def _folder(ws: Workspace) -> Path:
        return ws.root / ".ui" / JOINING

    def begin(self, ws: Workspace) -> tuple[Workspace, dict]:
        """The folder where the video that waits is tried, and what its keyframes step reads."""
        from .server import _link_or_copy

        entry = self.waiting(ws)
        path = entry and self.file(ws, entry)
        if not path:
            raise RuntimeError("there is no video to add")
        self.recover(ws, left=0)
        work = Workspace(self._folder(ws))
        frames, m = ws.frame_paths(), ws.load_manifest()
        masks = [ws.mask_for(f.name) for f in frames]
        if "mask" in ws.stale_stages() or not all(p.is_file() for p in masks):
            masks = []  # made again with the new ones
        work.folder("frames"), work.folder("masks")
        for p in frames:
            _link_or_copy(p, work.frames / p.name)
        for p in masks:
            _link_or_copy(p, work.masks / p.name)
        if ws.sparse.is_dir():  # where the cameras are now: sfm looks whether they still fit
            work.sparse.mkdir(parents=True)
            for p in ws.sparse.glob("*.bin"):
                _link_or_copy(p, work.sparse / p.name)
        work._write_manifest({"frames": m.get("frames") or {}})
        self._save(ws, [e if e["state"] == "in" else {**e, "state": "new"} for e in self.added(ws)])
        return work, {**{n: None for n in by_video([p.name for p in frames])}, entry["number"]: str(path)}

    def commit(self, ws: Workspace, work: Workspace) -> None:
        """They join: what was made in the folder becomes the scan's."""
        with self.app.video_lock:
            swap = work.root / SWAP
            tmp = swap.with_suffix(".tmp")
            tmp.write_text(json.dumps({"number": self.waiting(ws)["number"]}))
            tmp.replace(swap)
            self._swap(ws, work)

    def _swap(self, ws: Workspace, work: Workspace) -> None:
        """Every step can be done again from wherever it stopped."""
        number, old = json.loads((work.root / SWAP).read_text())["number"], work.folder("old")
        for d in DIRS:
            new, mine = work.root / d, ws.root / d
            if new.is_dir():
                if mine.is_dir():
                    if (old / d).exists():
                        shutil.rmtree(old / d)
                    mine.replace(old / d)
                new.replace(mine)
        made, m = work.load_manifest(), ws.load_manifest()
        m.update({s: made[s] for s in STEPS if s in made})
        m["diagnostics"] = {**m.get("diagnostics", {}), **{s: d for s, d in made.get("diagnostics", {}).items() if s in STEPS}}
        ws._write_manifest(m)
        ws.folder(".stamps")
        for s in STEPS:
            if (work.root / ".stamps" / s).is_file():
                shutil.copy2(work.root / ".stamps" / s, ws.root / ".stamps" / s)
        self._keep_logs(ws, work)
        known = {(h["stage"], h.get("started")) for h in ws.history()}
        for h in work.history():
            if (h["stage"], h.get("started")) not in known:
                ws.append_history(h)
        self._save(ws, [{**e, "state": "in"} if e["number"] == number else e for e in self.added(ws)])
        shutil.rmtree(work.root)
        log.info("scan %s: video %d joined", ws.root.name, number)

    @staticmethod
    def _keep_logs(ws: Workspace, work: Workspace) -> None:
        for p in work.logs.glob("*.log"):
            ws.folder("logs")
            shutil.copy2(p, ws.logs / p.name)

    def drop(self, ws: Workspace, work: Workspace, apart: bool = False) -> None:
        """They don't join, or the run ended before it was known: the scan stays as it was."""
        with self.app.video_lock:
            if not ws.root.is_dir() or (work.root / SWAP).exists():
                return
            self._keep_logs(ws, work)
            if apart:
                self._save(ws, [e if e["state"] == "in" else {**e, "state": "apart"} for e in self.added(ws)])
            shutil.rmtree(work.root, ignore_errors=True)

    def recover(self, ws: Workspace, left: float = LEFT) -> None:
        """What an app that was killed left: a swap that had begun is finished, anything else goes."""
        folder = self._folder(ws)
        if not folder.is_dir():
            return
        if (folder / SWAP).is_file():
            with self.app.video_lock:
                return self._swap(ws, Workspace(folder)) if (folder / SWAP).is_file() else None  # else: a run did it meanwhile
        if time.time() - max((p.stat().st_mtime for p in [folder, *folder.glob("*"), *folder.glob("logs/*")] if p.exists()), default=0) >= left:
            shutil.rmtree(folder, ignore_errors=True)

    def recover_all(self) -> None:
        for d in self.app.root.glob(f"*/.ui/{JOINING}"):
            try:
                self.recover(Workspace(d.parent.parent, create=False))
            except (OSError, ValueError, KeyError) as e:  # one scan's trouble is not the others'
                log.warning("could not finish or clear what was being joined in %s: %s", d.parent.parent.name, e)
