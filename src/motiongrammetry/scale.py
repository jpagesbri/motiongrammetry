"""A scan's real size, set from one known length: two points picked on the model and the distance
between them. SfM's own scale is arbitrary, so until this is set only ratios and angles mean anything.

Kept in scale.json like the orientation set by hand: against the cameras it was set on (images.bin's
time), so it lapses when they are re-run. The meshes stay in the reconstruction's frame; the scale is
applied when a size is shown and on export (exports.py).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from .workspace import RAW_MESH, Workspace

SCALE = "scale.json"
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}  # in millimetres
SLACK = 1.0  # s, as Workspace.stale_causes: files written together


def _cameras(ws: Workspace) -> int | None:
    p = ws.sparse / "images.bin"
    return p.stat().st_mtime_ns if p.exists() else None


def _read(ws: Workspace) -> dict | None:
    try:
        d = json.loads((ws.root / SCALE).read_text())
        return d if float(d["mm_per_unit"]) > 0 and d["unit"] in UNITS and len(d["points"]) == 2 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def mm_per_unit(ws: Workspace) -> float | None:
    """Millimetres per unit of the reconstruction's frame, while the cameras it was set on are current."""
    d = _read(ws)
    return float(d["mm_per_unit"]) if d and d.get("cameras") == _cameras(ws) is not None else None


def made_before_cameras(ws: Workspace, mesh: Path) -> bool:
    """Was this mesh (or the one it comes from) made before the cameras were last run? It is then in
    the earlier reconstruction's frame, with another scale: neither a length picked on it nor the
    scan's real size applies to the other."""
    cams = ws.output_mtime("sfm")
    if cams is None:
        return False
    times = [mesh.stat().st_mtime]
    if mesh.is_relative_to(ws.mesh):  # made from the clean mesh, itself made from a raw one
        used = ws.load_manifest().get("clean", {}).get("input")
        raw = RAW_MESH.get(ws.mesh_producer(used if used else ws.raw_mesh()) or "")
        times.append(ws.output_mtime("clean"))
        if raw and (ws.root / raw).exists():
            times.append((ws.root / raw).stat().st_mtime)
    return any(t is not None and cams > t + SLACK for t in times)


def state(ws: Workspace) -> dict:
    """For the page. ``lapsed``: set on cameras that were re-run since (its length is still given, to
    be offered again; its points mean nothing any more). ``behind``: the layers made before the
    current cameras (made_before_cameras)."""
    d, cams, mm = _read(ws), _cameras(ws), mm_per_unit(ws)
    c = ws.mesh / "custom"
    layers = {"raw": ws.raw_mesh(), "clean": ws.mesh / "mesh_clean.ply", "textured": ws.mesh / "textured.ply",
              "custom": c / "textured.ply" if (c / "textured.ply").exists() else c / "mesh_clean.ply"}
    return {"set": mm is not None, "lapsed": d is not None and mm is None, "mm_per_unit": mm,
            "points": d["points"] if mm is not None else None,
            "length": d["length"] if d else None, "unit": d["unit"] if d else None,
            "cameras": None if cams is None else str(cams),  # a string: too big for a JavaScript number
            "behind": [k for k, p in layers.items() if p is not None and p.exists() and made_before_cameras(ws, p)]}


def save(ws: Workspace, points, length=None, unit: str = "mm", cameras: str | None = None) -> None:
    """Set the scale: ``points`` (two, in the reconstruction's frame) are ``length`` apart. None drops
    it. ``cameras``: the state's, as the page had it when they were picked; refused if re-run since."""
    p = ws.root / SCALE
    if points is None:
        p.unlink(missing_ok=True)
        return
    try:
        P, mm = np.asarray(points, float), float(length)
    except (TypeError, ValueError):
        raise ValueError("points: two [x, y, z]; length: a number") from None
    if P.shape != (2, 3) or not np.isfinite(P).all():
        raise ValueError("points: two [x, y, z]")
    if not isinstance(unit, str) or unit not in UNITS:
        raise ValueError(f"unit: one of {', '.join(UNITS)}")
    if not (math.isfinite(mm) and mm > 0):
        raise ValueError("length: a number above 0")
    apart = float(np.linalg.norm(P[1] - P[0]))
    ratio = mm * UNITS[unit] / apart if apart > 0 else math.inf
    if not (math.isfinite(ratio) and ratio > 0):
        raise ValueError("points: two different ones")
    now = _cameras(ws)
    if now is None:
        raise FileNotFoundError("cameras (run sfm first)")
    if cameras is not None and str(cameras) != str(now):
        raise ValueError("the cameras were re-run since these points were picked: pick them again")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"points": P.tolist(), "length": mm, "unit": unit, "mm_per_unit": ratio, "cameras": now}))
    tmp.replace(p)
