"""`mg` command line: run the whole pipeline or any single stage on a workspace folder."""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

from . import __version__
from .workspace import Workspace

log = logging.getLogger("motiongrammetry")


def cmd_doctor(_: argparse.Namespace) -> int:
    from . import mvs

    def has(mod: str) -> bool:
        return importlib.util.find_spec(mod) is not None

    rows = [("ffmpeg (optional)", shutil.which("ffmpeg") is not None, "")]
    import pycolmap

    rows.append((f"pycolmap {pycolmap.__version__}", True,
                 "CUDA" if getattr(pycolmap, "has_cuda", False) else "CPU only (SIFT + GLOMAP are fine on CPU)"))
    backend = mvs.available()
    rows.append(("OpenMVS", backend is not None, backend or
                 f"docker build -f docker/openmvs.Dockerfile -t {mvs.DOCKER_IMAGE} docker/"))
    rows.append(("rembg (masks)", has("rembg"), "" if has("rembg") else "uv pip install 'motiongrammetry[mask]'"))
    cuda = False
    if has("torch"):
        import torch

        cuda = torch.cuda.is_available()
        rows.append((f"torch {torch.__version__}", True, "CUDA" if cuda else "CPU"))
    else:
        rows.append(("torch (VGGT)", False, "uv pip install torch torchvision"))
    vggt_deps = [m for m in ("huggingface_hub", "einops", "safetensors") if not has(m)]
    from .checks import vggt_env

    env = vggt_env()
    if env and "error" not in env:  # the Docker image's separate VGGT environment
        rows.append((f"vggt (in {env['python'].rsplit('/bin', 1)[0]})", True, "CUDA" if env["cuda"] else "CPU"))
        cuda = cuda or env["cuda"]
        vggt_deps = []
    rows.append(("vggt", (has("vggt") or bool(env and "error" not in env)) and not vggt_deps,
                 "uv pip install --no-deps git+https://github.com/facebookresearch/vggt" if not has("vggt") else
                 f"uv pip install {' '.join(vggt_deps)}" if vggt_deps else ""))
    for name, ok, note in rows:
        print(f"  {'ok ' if ok else '-- '} {name:<28} {note}")
    from .checks import accel

    acc = accel()
    print(f"\nGPU: {acc['gpu'] or 'none usable'}")
    for step, (dev, note) in acc["steps"].items():
        print(f"  {step:<8} {dev:<8} {note}")
    print("\nAvailable paths:")
    print(f"  mvs   (SfM + OpenMVS, textured): {'yes' if backend else 'no'}")
    vggt_ok = has("vggt") or bool(env and "error" not in env)
    print(f"  vggt  (feed-forward + TSDF):     {'yes' if vggt_ok else 'no'}{'' if cuda else ' (CPU: <=24 frames, slow)'}")
    print(f"  2dgs  (Gaussian surfels):        {'run here' if cuda else 'export with `mg export-2dgs`, run on a CUDA host'}")
    return 0


def _options(a: argparse.Namespace) -> dict:
    from .options import OPTIONS, resolve

    explicit = {o.name: getattr(a, o.name, None) for o in OPTIONS}
    if getattr(a, "options_json", None):  # used by the web UI
        explicit.update(json.loads(a.options_json))
    return resolve(explicit, getattr(a, "preset", None))


def cmd_stage(a: argparse.Namespace) -> int:
    from .pipeline import run_stage

    ws, o, video = Workspace(a.work), _options(a), getattr(a, "video", None)
    if getattr(a, "videos_json", None):  # used by the web UI: every video of the scan
        video = {int(n): v for n, v in json.loads(a.videos_json).items()}
    elif getattr(a, "add", False):  # beside the keyframes there are
        from .frames import MOST_VIDEOS, by_video

        there = by_video([f.name for f in ws.frame_paths()])
        if not there:
            raise RuntimeError(f"{ws.root} has no keyframes yet: run frames without --add for the first video")
        if max(there) >= MOST_VIDEOS:
            raise RuntimeError(f"a scan can have up to {MOST_VIDEOS} videos")
        video = {**dict.fromkeys(there), max(there) + 1: video}
    if getattr(a, "keep", False):
        o["masks_kept"] = True
    return run_stage(ws, a.cmd, o, video)


def cmd_check(a: argparse.Namespace) -> int:
    from . import checks
    from .diagnostics import EXIT_OK, EXIT_PREFLIGHT
    from .workspace import STAGES

    ws = Workspace(a.work)
    o = _options(a)
    worst = EXIT_OK
    for stage in [s for s in STAGES if s in (a.stages or STAGES)]:
        diags = checks.preflight(stage, ws, o, a.video)
        mark = "FAIL" if any(d.level == "error" for d in diags) else "warn" if diags else " ok "
        print(f"[{mark}] {stage}")
        for d in diags:
            print(f"        {d.level}: {d.message}" + (f"\n          -> {d.hint}" if d.hint else ""))
        if mark == "FAIL":
            worst = EXIT_PREFLIGHT
    stale = ws.stale_stages()
    if stale:
        print(f"\nstale outputs (older than their inputs): {', '.join(stale)}")
    return worst


def cmd_check_cameras(a: argparse.Namespace) -> int:
    from .checks import camera_path_diags
    from .diagnostics import EXIT_GATE, EXIT_OK
    from .sfm import PATH_STILL_FRACTION, camera_path_from_reconstruction, load_reconstruction

    ws = Workspace(a.work)
    recon = load_reconstruction(ws)
    names = [f.name for f in ws.frame_paths()] or None  # unplaced keyframes count as gaps
    p = camera_path_from_reconstruction(recon, names)
    if not p["checked"]:
        print(f"camera path: not checked ({p['cameras']} cameras placed)")
        return EXIT_OK
    if p["collapsed"]:
        print(f"camera path: {p['cameras']} cameras, median step {p['median_step']:.3g} between keyframes for a usual "
              f"distance of {p['usual_distance']:.4g} from the centre: {p['still_steps']} of {p['steps']} steps "
              f"are ~0 (under ×{PATH_STILL_FRACTION:g} that distance)")
    else:
        print(f"camera path: {p['cameras']} cameras, median step {p['median_step']:.4g} between keyframes, "
              f"largest ×{p['max_step_ratio']:g} (flagged over ×{p['jump_factor']:g}); farthest camera "
              f"×{p['max_far_ratio']:g} the usual distance from the centre (flagged over ×{p['far_factor']:g})")
    diags = camera_path_diags(p)
    for d in diags:
        print(f"  {d.level}: {d.message}\n    -> {d.hint}")
    if not diags:
        print("  ok: no breaks")
    return EXIT_GATE if diags else EXIT_OK


def cmd_logs(a: argparse.Namespace) -> int:
    ws = Workspace(a.work)
    hist = ws.history()
    if a.stage:
        hist = [h for h in hist if h["stage"] == a.stage]
    if a.list or not hist:
        for h in hist[-(a.n or 30):]:
            when = time.strftime("%m-%d %H:%M:%S", time.localtime(h["started"]))
            ndiag = len(h.get("diagnostics") or [])
            print(f"{when}  {h['stage']:<8} {h['status']:<17} {h.get('duration', 0):>7.0f}s  "
                  f"{ndiag} diag  {h.get('log') or h.get('reason', '')}")
        if not hist:
            print("no runs recorded yet")
        return 0
    last = next((h for h in reversed(hist) if h.get("log")), None)
    if last is None:
        print("no log files recorded")
        return 1
    lines = (ws.root / last["log"]).read_text(errors="replace").splitlines()
    if not a.all:
        lines = [ln for ln in lines if not _is_glog(ln)]
    print(f"# {last['stage']} {last['status']} -- {ws.root / last['log']}")
    print("\n".join(lines[-(a.n or 80):]))
    for d in last.get("diagnostics") or []:
        print(f"! {d['level']} {d['code']}: {d['message']}" + (f"\n    -> {d['hint']}" if d.get("hint") else ""))
    return 0


def _is_glog(line: str) -> bool:
    return len(line) > 9 and line[0] in "IW" and line[1:9].isdigit()


def cmd_notices(args: argparse.Namespace) -> int:
    from .credits import notices

    text = notices()
    if args.output:
        Path(args.output).write_text(text)
        print(f"wrote {args.output} ({len(text) // 1024} kB)")
    else:
        sys.stdout.write(text)
    return 0


def cmd_presets(_: argparse.Namespace) -> int:
    from .presets import PRESETS

    for name, p in PRESETS.items():
        opts = ", ".join(f"{k}={v}" for k, v in p["options"].items())
        print(f"{name}\n    {p['description']}\n    sets: {opts}\n")
    return 0


def cmd_export_2dgs(a: argparse.Namespace) -> int:
    from .splat import export_2dgs

    ws = Workspace(a.work)
    out = Path(a.out) if a.out else ws.root / "splat"
    replaced = out.exists()
    out = export_2dgs(ws, out, a.masked)
    print(f"2DGS dataset -> {out}{' (replaced the dataset that was there)' if replaced else ''}\n"
          f"  run: {out / 'run_2dgs.sh'} on a CUDA machine, then\n"
          f"  mg clean {ws.root} --mesh <out/train/ours_30000/fuse_post.ply>")
    return 0


def cmd_export(a: argparse.Namespace) -> int:
    import shutil

    from . import exports

    ws = Workspace(a.work)
    items = []
    for spec in a.content:  # content[:format], e.g. print:3mf, textured (its first format)
        content, _, fmt = spec.partition(":")
        if content not in exports.CONTENTS:
            raise SystemExit(f"unknown content {content!r}: one of {', '.join(exports.CONTENTS)}")
        items.append({"content": content, "format": fmt or exports.CONTENTS[content][1][0]})
    options = {k: v for k, v in {"up": a.up, "height_mm": a.height, "mode": a.print_mode, "stand": a.print_stand,
                                 "min_wall": a.print_min_wall, "shell": a.print_shell, "shell_side": a.print_shell_side,
                                 "base": a.print_base}.items() if v is not None}
    out, folder = _export_target(a.out)  # checked before the export, which can take minutes
    r = exports.export(ws, {"items": items, "source": "custom" if a.custom else "pipeline", "options": options})
    src = exports.export_file(ws, r["file"])
    dst = out / r["file"] if folder else out
    for f in r["files"]:
        print(f"{f['label']} ({f['format']}): {'reused' if f['cached'] else 'made'}, {f['size'] / 1e6:.1f} MB"
              + (", at its real size" if (f.get("info") or {}).get("real_size") else ""))
        for i in f.get("issues", []):
            print(f"  {i['level']}: {i['message']}" + (f" -> {i['hint']}" if i.get("hint") else ""))
    if not folder and dst.suffix.lower() != src.suffix.lower():
        print(f"warning: {dst.name} {f'ends in {dst.suffix}' if dst.suffix else 'has no extension'}, "
              f"but the export is a {src.suffix} file")
    if dst.is_dir():
        raise SystemExit(f"mg export: {dst} is a folder; give another --out")
    replaced = dst.exists()
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not (replaced and dst.samefile(src)):  # --out into the scan's own export folder
            shutil.copyfile(src, dst)
    except OSError as e:
        raise SystemExit(f"mg export: cannot write {dst}: {e.strerror or e}") from None
    print(f"-> {dst.absolute()}" + (" (replaced the file that was there)" if replaced else ""))
    return 0


def cmd_shapes(a: argparse.Namespace) -> int:
    from . import shapes
    from .scale import made_before_cameras, mm_per_unit

    try:
        ws = Workspace(a.work, create=False)
    except FileNotFoundError:
        raise SystemExit(f"mg shapes: no scan in {a.work}") from None
    said = [-1.0]

    def progress(share: float, what: str) -> None:
        if share >= said[0] + 0.02:  # a run takes seconds: a line every 2%
            said[0] = share
            log.info("%s (%.0f%%)", what, 100 * share)

    if a.build:
        return _build_model(a, ws, progress)
    if a.part or a.as_measured:
        raise SystemExit("mg shapes: --part and --as-measured go with --build")
    d = shapes.detect(ws, a.tolerance, progress)
    if a.quiet:
        return 0
    if a.json:
        print(json.dumps(d))
        return 0
    behind = made_before_cameras(ws, ws.root / d["mesh"]["file"])
    print(f"Shapes of the {d['mesh']['kind']} mesh, within {d['tolerance']:g}% of the object's size ({d['seconds']:.0f} s)\n")
    print(shapes.report(d, None if behind else mm_per_unit(ws)))
    return 0


def _build_model(a: argparse.Namespace, ws: Workspace, progress) -> int:
    from . import shapemodel, shapes
    from .scale import made_before_cameras, mm_per_unit

    use = {}
    for x in a.part:
        k, _, use[k] = x.partition("=")
    found = shapes.load(ws)
    if not a.quiet and (found is None or shapes.outdated(ws, found) or a.tolerance not in (None, found["tolerance"])):
        shapes.detect(ws, a.tolerance, lambda share, what: progress(0.8 * share, what))
    m = shapemodel.make(ws, not a.as_measured, use, progress)
    if a.quiet:
        return 0
    if a.json:
        print(json.dumps(m))
        return 0
    behind = made_before_cameras(ws, ws.root / m["mesh"]["file"])
    print(shapemodel.report(m, None if behind else mm_per_unit(ws)))
    print(f"\nKept in {ws.root / shapes.FOLDER}; the scan's own mesh is as it was. mg export {ws.root} shapes makes an STL of it.")
    return 0


EXPORT_OUT_RULES = """\
--out, a file or a folder:
  DIR/ (ends in /)      a folder, made with any missing parents; the file goes inside
                        under its own name: <scan>-<content>.<ext> (orbit-print.stl),
                        or <scan>-export.zip for several contents
  an existing folder    the same
  NAME.EXT, new         a file of that name, with any missing folders above it made;
                        a warning if its extension isn't the export's
  NAME, new, no ext     a folder, as with a trailing /
  an existing file      that file
  no --out              the current folder
A file already there is replaced, and the last line says so:
  -> /path/to/orbit-print.stl (replaced the file that was there)
The last line always names the file written."""


def _export_target(out: str | None) -> tuple[Path, bool]:
    """Where `mg export --out` writes, and whether it is a folder (EXPORT_OUT_RULES)."""
    if not out:
        return Path.cwd(), True
    p = Path(out).expanduser()
    slash = out.endswith(("/", os.sep) + ((os.altsep,) if os.altsep else ()))
    if slash and p.exists() and not p.is_dir():
        raise SystemExit(f"mg export: --out {out} ends in / but {p} is a file, not a folder")
    folder = slash or p.is_dir() or (not p.exists() and not p.suffix)
    for anc in [p if folder else p.parent, *(p if folder else p.parent).parents]:
        if anc.exists():  # the first folder that is there must be a folder, to make the rest in
            if not anc.is_dir():
                raise SystemExit(f"mg export: cannot make a folder inside {anc}: it is a file")
            break
    return p, folder


def cmd_ui(a: argparse.Namespace) -> int:
    from .web.server import serve

    names = [n.strip() for n in os.environ.get("MG_ALLOW_HOSTS", "").split(",") if n.strip()]
    serve(Path(a.root), a.host, a.port, [*names, *a.allow_host])
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    from .pipeline import run_pipeline

    ws = Workspace(a.work)
    if a.stages:
        stages = a.stages
    else:
        stages = ["frames"] + ([] if a.no_mask else ["mask"])
        stages += ["sfm", "mvs", "clean"] + ([] if a.no_texture else ["texture"]) if a.method == "mvs" \
            else ["vggt", "clean"]
    rc = run_pipeline(ws, stages, _options(a), a.video)
    if rc == 0:
        print(f"\ndone. outputs in {ws.mesh}")
    else:
        print(f"\nfailed (exit {rc}). details: mg logs {ws.root}", file=sys.stderr)
    return rc


def _add_options(sp: argparse.ArgumentParser, stages: list[str]) -> None:
    from .options import OPTIONS
    from .presets import PRESETS

    seen = set()
    for o in OPTIONS:
        if o.name in seen or not any(st in o.stages or "*" in o.stages for st in stages):
            continue
        seen.add(o.name)
        flag = "--" + o.name.replace("_", "-")
        if o.type is bool:
            sp.add_argument(flag, action="store_true", default=None, help=o.help)
        else:
            sp.add_argument(flag, type=o.type, default=None, help=f"{o.help} (default {o.default})",
                            choices=list(o.choices) if o.choices else None)
    sp.add_argument("--preset", choices=list(PRESETS), help="option set for a known capture problem (mg presets)")
    sp.add_argument("--options-json", help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    from .workspace import STAGES

    p = argparse.ArgumentParser(prog="mg", description="Video -> 3D mesh (motiongrammetry). "
                                "Exit codes: 0 ok, 1 failed, 2 quality gate failed, 3 pre-flight failed, 130 cancelled.")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--version", action="version", version=f"motiongrammetry {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="check installed backends").set_defaults(fn=cmd_doctor)
    sub.add_parser("presets", help="list option presets for common capture problems").set_defaults(fn=cmd_presets)
    sp = sub.add_parser("notices", help="third-party licenses and notices (THIRD_PARTY_NOTICES) for redistribution")
    sp.add_argument("-o", "--output", help="write to this file instead of stdout")
    sp.set_defaults(fn=cmd_notices)

    helps = {"frames": "select sharp, evenly spaced keyframes from a video",
             "mask": "segment the subject in every keyframe",
             "sfm": "camera poses with COLMAP/GLOMAP",
             "mvs": "dense reconstruction + meshing with OpenMVS",
             "vggt": "feed-forward cameras + depth (VGGT) fused into a mesh",
             "clean": "carve background with masks, remove the desk, floaters; export GLB",
             "texture": "texture the cleaned mesh with OpenMVS"}
    for stage in STAGES:
        sp = sub.add_parser(stage, help=helps[stage])
        if stage == "frames":
            sp.add_argument("video")
            sp.add_argument("--add", action="store_true", help="add this video's keyframes to those there are, to fill a side "
                            "that is missing (then run mask --keep and sfm); without it they are replaced")
            sp.add_argument("--videos-json", help=argparse.SUPPRESS)
        if stage == "mask":
            sp.add_argument("--keep", action="store_true", help="keep the masks there are: only keyframes without one")
        sp.add_argument("work", help="workspace folder")
        _add_options(sp, [stage])
        sp.set_defaults(fn=cmd_stage)

    sp = sub.add_parser("run", help="full pipeline with checks; stops at the first failing stage")
    sp.add_argument("video")
    sp.add_argument("work")
    sp.add_argument("--method", choices=["mvs", "vggt"], default="mvs")
    sp.add_argument("--no-mask", action="store_true", help="skip segmentation (no background carving)")
    sp.add_argument("--no-texture", action="store_true")
    sp.add_argument("--stages", nargs="+", choices=STAGES, help="run exactly these stages")
    _add_options(sp, STAGES)
    sp.set_defaults(fn=cmd_run)

    sp = sub.add_parser("check", help="pre-flight checks only: what would fail, and why")
    sp.add_argument("work")
    sp.add_argument("--video")
    sp.add_argument("--stages", nargs="+", choices=STAGES)
    _add_options(sp, STAGES)
    sp.set_defaults(fn=cmd_check)

    sp = sub.add_parser("check-cameras", help="check the camera path of the scan's SfM model for breaks (jumps "
                        "between keyframes, cameras far from the rest); reads only, exit 2 if any")
    sp.add_argument("work")
    sp.set_defaults(fn=cmd_check_cameras)

    sp = sub.add_parser("logs", help="show the last stage log, or the run history")
    sp.add_argument("work")
    sp.add_argument("--stage", choices=STAGES)
    sp.add_argument("--list", action="store_true", help="run history instead of a log")
    sp.add_argument("--all", action="store_true", help="include COLMAP internals")
    sp.add_argument("-n", type=int, help="number of lines / entries")
    sp.set_defaults(fn=cmd_logs)

    sp = sub.add_parser("export-2dgs", help="package a 2D Gaussian Splatting dataset for a GPU host")
    sp.add_argument("work")
    sp.add_argument("--out", help="the dataset folder (default WORK/splat); a folder already there is replaced "
                    "only if it holds an earlier 2DGS dataset (its run_2dgs.sh) or nothing")
    sp.add_argument("--masked", action="store_true", help="train on the subject only (masks in alpha)")
    sp.set_defaults(fn=cmd_export_2dgs)

    sp = sub.add_parser("export", help="take files out of a scan (as the web UI's Export window): made when "
                        "asked, reused until the scan changes", epilog=EXPORT_OUT_RULES,
                        formatter_class=argparse.RawDescriptionHelpFormatter)
    sp.add_argument("work")
    sp.add_argument("content", nargs="+", help="content[:format]: textured[:glb|obj], mesh[:glb|ply|obj], print[:stl|3mf], "
                    "shapes[:stl] (the model made of shapes), raw[:ply|obj|glb], cloud, cameras; several make one zip")
    sp.add_argument("--custom", action="store_true", help="the version edited in the web UI's editor")
    sp.add_argument("--out", help="file or folder to copy the result to (default: here); a trailing / or a name "
                    "without an extension is a folder, made if missing (see below)")
    sp.add_argument("--up", choices=["auto", "plane", "camera", "none"])
    sp.add_argument("--height", type=float, help="height in mm (GLB in metres). Without it: the real size set in the web UI, "
                    "if any; else as scanned, and prints at the scan's print height")
    sp.add_argument("--print-mode", choices=["auto", "solid", "shell"])
    sp.add_argument("--print-stand", choices=["auto", "none"])
    sp.add_argument("--print-min-wall", type=float)
    sp.add_argument("--print-shell", type=float)
    sp.add_argument("--print-shell-side", choices=["inward", "outward", "both"])
    sp.add_argument("--print-base", type=float, help="share of the height flattened at the bottom (0-0.2)")
    sp.set_defaults(fn=cmd_export)

    sp = sub.add_parser("shapes", help="find a scan's flat faces, cylinders and spheres, and measure them (the web UI's Find shapes)",
                        description="Finds the flat faces, cylinders and spheres of a scan's mesh (your edits, when there are any, else "
                        "the clean mesh) and measures them: in mm when the scan has a real size, else relative to its own size. The mesh "
                        "is only read; the result is kept in WORK/shapes/ and shown in the web UI.")
    sp.add_argument("work")
    sp.add_argument("--tolerance", type=float, metavar="PCT", help="how far from a shape its surface may be, in %% of the object's size "
                    "(default 0.4): less for a very smooth scan, more for a rough one")
    sp.add_argument("--build", action="store_true", help="build the clean model those shapes make, as a closed solid beside the scan's mesh "
                    "(they are found first when needed)")
    sp.add_argument("--part", action="append", default=[], metavar="ID=in|out", help="with --build: use a part or leave it out, instead of "
                    "what is proposed (repeat it). Whether it adds or cuts comes from the scan")
    sp.add_argument("--as-measured", action="store_true", help="with --build: don't tidy the shapes up first (join, make flat, parallel, square, coaxial, equal)")
    out = sp.add_mutually_exclusive_group()
    out.add_argument("--json", action="store_true", help="print the result as JSON (lengths in the reconstruction's units)")
    out.add_argument("--quiet", action="store_true", help="print no result, only the progress")
    sp.set_defaults(fn=cmd_shapes)

    sp = sub.add_parser("ui", help="local web UI: run stages, follow progress, preview results in 3D")
    sp.add_argument("--root", default="workspaces", help="folder holding one sub-folder per workspace")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="also answer when opened as NAME, e.g. your computer's private name my-pc.example.ts.net behind "
                    "`tailscale serve` (repeatable; also MG_ALLOW_HOSTS, comma-separated)")
    sp.set_defaults(fn=cmd_ui)
    return p


def main(argv: list[str] | None = None) -> int:
    import signal

    args = build_parser().parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    from .pipeline import _cancel_signal

    for sig in (signal.SIGTERM, signal.SIGHUP):  # re-installed after native imports in run_stage
        signal.signal(sig, _cancel_signal)
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        log.error("cancelled")
        return 130
    except BrokenPipeError:  # output piped into `head` etc.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (RuntimeError, ValueError) as e:
        log.error("%s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
