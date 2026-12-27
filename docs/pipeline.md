# The pipeline

What each stage does, the command line, how failures are caught, and the lessons behind the defaults.

## Stages

`mg` is the glue the off-the-shelf tools are missing: it turns a raw orbit video into
the inputs SfM/MVS/splatting expect, picks the best reconstruction backend for the
machine it runs on, and turns their raw output (subject + floor + walls + floaters)
into just the subject.

```
video ──► frames ──► mask ──► poses ──────────► dense mesh ──► clean ──► texture ──► textured.ply
          motion-    BiRefNet/ COLMAP 4 /          OpenMVS        silhouette  OpenMVS
          aware      IS-Net    GLOMAP + loop       ── or ──       carving,
          keyframes            closure             VGGT + TSDF    floaters,
                               ── or ──            ── or ──       manifold
                               VGGT (feed-forward) 2DGS (GPU)
```

| stage | what it adds |
|---|---|
| `mg frames` | Keyframes spaced by **viewpoint change** (optical-flow parallax), not time: pauses collapse, fast sweeps get more frames; the sharpest frame of each segment is kept and blurry ones are rejected against their local neighbourhood. |
| `mg mask` | Subject segmentation (`--mask-model person` for people). **BiRefNet** on an NVIDIA GPU with at least 11 GB, IS-Net / U²-Net on CPU (BiRefNet takes ~1 min and ~7 GB RAM per frame on a laptop CPU; force it with `object-hq` / `person-hq`). Masks follow the COLMAP convention. |
| `mg sfm` | pycolmap 4 SIFT → sequential matching + sparse all-pairs **loop closure** (no vocab tree needed) → **GLOMAP** global mapper (falls back to incremental), undistortion. Single-focal `RADIAL` camera by default (see below). `--mask-sfm` for turntables. |
| `mg mvs` | OpenMVS dense point cloud + Delaunay mesh (CPU; native or Docker). |
| `mg vggt` | **VGGT** feed-forward cameras + depth fused with a TSDF (numpy + marching cubes) — no SfM/MVS at all; robust to blur and low texture. Also writes a COLMAP model so every later stage works. |
| `mg export-2dgs` | Self-contained **2D Gaussian Splatting** dataset + run script for a CUDA host (`--masked` trains on the subject only). |
| `mg clean` | **Silhouette carving** with the masks (removes floor/walls by visual-hull reasoning, tolerant to per-view mask mistakes), **support-plane removal** (desk/floor found by RANSAC on background points of the dense cloud, validated against the subject), floater removal (pieces measured against the one with the most faces, not the largest area: a misplaced camera leaves a few huge triangles; with `--no-masks` only that densest piece is kept, the subject or a scene's rooms), manifold repair, optional decimation. GLB is **gravity-aligned** (Y-up from the desk normal, else the mean camera up-vector) and centred. |
| `mg texture` | OpenMVS texturing of the *cleaned* mesh → `textured.ply` + PNG. |
| `mg export` | The files to take out (GLB, OBJ, PLY, the 3D print as STL / 3MF, the dense cloud, the COLMAP cameras), made when asked and reused until the scan changes (`exports.py`; the web UI's Export window). |
| `mg shapes` | Not a step of the pipeline: finds the **flat faces, cylinders and spheres** of the finished mesh and measures them (`shapes.py`, `shapefit.py`; the web UI's Find shapes, see [below](#find-shapes)). |
| `mg doctor` | Which backends are usable on this machine. |

## Command line

```bash
mg run capture.mp4 work/                          # objects
mg run capture.mp4 work/ --preset person          # people
mg run capture.mp4 work/ --preset low-texture     # dark/plain objects
mg run capture.mp4 work/ --method vggt            # feed-forward (GPU recommended)
mg check work/                                    # what would fail, and why
mg check-cameras work/                            # breaks in the camera path of an existing SfM model
mg logs work/ --list                              # run history
```

Taking files out with `mg export` (made when asked, reused until the scan changes; several
contents make one zip, `work-export.zip`, with a folder per content):

```bash
mg export work/ textured --out exports/           # -> exports/work-textured.glb (exports/ made if missing)
mg export work/ print --out exports/              # -> exports/work-print.stl, next to it
mg export work/ print:3mf --out shoe.3mf          # -> shoe.3mf
```

`--out` is a folder when it ends in `/`, is a folder already, or is a new name without an
extension (`--out exports`); a missing folder is made, with its parents, and the file goes inside
under its own name. A new name with an extension is the file itself (its missing folders are
made too, and a warning says so if the extension isn't the export's). A file that is already there
is replaced, and the last line says so: `-> …/work-print.stl (replaced the file that was there)`.
That line always names the file written. Without `--out`, the file goes in the current folder.

Or stage by stage (each reads/writes `work/`, see `workspace.py`):

```bash
mg frames capture.mp4 work --num 150
mg mask work --mask-model person
mg sfm work
mg mvs work --resolution-level 1
mg clean work
mg texture work
```

A second video of the same object, for a side the first one misses ([what it needs](#several-videos)):

```bash
mg frames side.mp4 work --add
mg mask work --keep
mg sfm work            # warns if the videos don't join; then mvs, clean, texture as above
```

GPU surface reconstruction with 2DGS:

```bash
mg export-2dgs work --masked          # -> work/splat/ (or --out DIR: a new or empty folder, or an earlier dataset, replaced)
# on a CUDA machine with https://github.com/hbb1/2d-gaussian-splatting:
work/splat/run_2dgs.sh
# back here:
mg clean work --mesh work/splat/out/train/ours_30000/fuse_post.ply
```

## Which path?

| | `mvs` (default) | `vggt` | 2DGS |
|---|---|---|---|
| hardware | CPU | CUDA (CPU: ≤24 frames) | CUDA |
| detail | high, textured | medium (518 px depth) | high, smooth surfaces |
| robustness | needs texture + sharp frames | very robust | robust, needs good poses |
| scale | arbitrary (SfM) | arbitrary | from SfM |

Whichever path, give the scan its real size afterwards from one known length: Preview → the size line in the Layers
box (see [web-ui.md](web-ui.md)). It is kept in `scale.json`, and exports then use it (not the COLMAP cameras).

## Find shapes

`mg shapes work/` reads the scan's mesh (your edits when there are any, else the clean mesh) and writes `shapes/`: the
result, with lengths in the reconstruction's units, and a label per face. It prints them in mm when the scan has a real size, else relative
to the object's size taken as 100 u. `--tolerance` is how far from a shape its surface may be, in % of the object's size (default 0.4);
`--json` prints the result as it is kept.

How it works (`shapefit.py`, on Open3D, numpy and scipy):

1. Normals come from a smoothed copy, and the faces are gathered into some 13,000 even cells.
2. From seeds spread over the surface, the smoothest first, a plane, a cylinder and a sphere are fitted to a small patch and grown over the
   connected cells that lie on them **and face the same way**, fitted again until they stop growing. The largest is kept, its cells are taken away, and so on.
   There is no chance in it: the same mesh gives the same shapes.
3. A curved shape has to be needed: an almost flat end is a plane and not a piece of a huge sphere, and a band of a sphere is a cylinder.
4. Parts lying on one shape are joined, and each gets a last fit to the scan's own surface (least squares, `soft_l1`).
5. Every face is then matched (within 1.5 × the tolerance and 27°), absorbed by a shape beside it (2.75 ×, 50°) or left over. Absorbed
   faces don't change the fit.

It was compared with RANSAC with fixed seeds, on a real scan of a small pump and on solids of known size with scan-like bumps and missing
patches. Where both found a cylinder or sphere, their errors were alike (under 0.8% of the diameter with fine bumps, up to 1.2% with rough ones). But RANSAC took a tube's collar for a
sphere, and on the pump its body's diameter moved by ±1.1% from seed to seed, against ±0.02% for growing when the mesh is
turned, jittered or simplified. The pump's smallest shapes still come and go under such changes.

- The **±** of a diameter joins three things: twice its spread when an eighth of the surface is left out in turn, how much it moves when the shape may reach
  twice as far, and its fit error. On 84 diameters of such solids the true one was within it about 9 times in 10 (small holes less often: they come out a little too small).
  It says how well the scan pins the number down; a scan that is wrong as a whole, or a badly picked real size, is not in it.
- **Does it suit the scan?** Any smooth surface can be cut into flat and round bits. A real face ends at an edge, so it takes about the
  same area with a tolerance twice as wide; a bend goes on growing. Unless such steady shapes make up enough of the surface (48%, from 30% with a strict tolerance to 70% with a loose one), none are shown.
  The limits come from one real pump, one real plant and a few made-up solids and blobs, so expect to meet scans they judge wrongly.
  Shapes that are not steady are marked "less certain" in the list.
- **Not found:** cones, rings and free forms (they are left over, or cut into bits), and small holes, roundings and threads, which are below a video scan's noise.

### A model made of the shapes

`mg shapes work/ --build` (or the panel's **Model** tab) makes a clean, closed solid from the shapes found. `--part p3=in` (or `out`) uses a part or leaves it out (whether it adds or cuts is not a choice: the scan shows which side is solid),
`--as-measured` leaves the tidying up out. The geometry is `shapesolid.py`, with [manifold3d](https://github.com/elalish/manifold) for the solids; `shapemodel.py` keeps it with the scan.

1. **Tidying up.** A shape is made parallel or square to a larger one, put on its axis, given its radius or put level with it only when that moves the shape, over its own surface,
   by no more than **half the scan's roughness there**. So a rod that leans by 2° goes on leaning, and near misses are listed as left alone. When a cylinder was joined from halves that lean apart by more than twice its tilt, the scan doesn't say which way it points, and it may move by the whole roughness. Two pieces of a cylinder are joined when
   one cylinder fits both within the tolerance and at least one of them has no clear edges: a real step ends at an edge. Every change is kept with the measured value and its size.
2. **Parts.** A cylinder ends at the flat faces that bound it, else inside another part, else where the scan ends. Flat faces that face each other's inner side close a block; faces turned
   the other way, a pocket. One missing side of a block, as the one the object stood on, is put where the scan ends. Cylinders and pockets seen from inside are subtracted.
3. **What is proposed.** Flat strips of a cylinder that was found, without clear edges, close no block. A part is left out, with the reason, when it rests on a "less certain" shape, less than 200° of its turn is there, its diameter is open by more than 10%, more than 10%
   of it would be outside the scan (or, for a hole, is solid in it), or it changes nothing.
4. **Building.** Parts are added, then those to subtract are taken away; ends that were not seen reach a little into their neighbour, so no slivers are left. The result has to be a closed, valid solid or there is none, with the reason.
   The same mesh and choices give the same model.
5. **How far the scan is from it** is measured both ways: per face of the scan, inside or outside the model, and the share of the model's surface where the scan shows nothing. Areas of the scan further than 2.75 × the tolerance are listed, with their photos.

On made-up solids with 0.15% noise (a bracket, a tube with a collar, a plate with three holes, a cup, an L, a pocket) volumes come out within 1.5% and diameters mostly within 1%.

`shapes/model.json` is the model: a list of parts with what each does and of the surfaces they rest on, each with its origin and its measurements. The folder it names has the
solid, the part of each of its faces, the surface each face of the scan belongs to and its distance. Building needs only that list and the mesh, so parts that come from elsewhere than the search can be in it.

### Details the user adds

In the panel, an area of the scan is marked and becomes a part of its own (`shapedetail.py` the geometry, `shapemarks.py` what is kept). Marking needs the page; `mg shapes --build` includes the details that are kept, and `--part u1=out` leaves one out.

1. **In or out.** Every face of the area is measured from the model without the detail. The side with more of it (area × distance) decides: outside, the part is added; inside, it is taken away.
2. **What it can be.** Each kind is fitted to the faces that are clear of the model. A rectangle and a circle need a flat face; their outline has the area of the marked one and has to share at least 65% with it. A cylinder and a sphere have to curve the right way. The part is then tried on the
   model: what counts is how much nearer the scan gets, less the share of new surface the scan doesn't show. Under 50% it is no such shape. The best is suggested, with a slight preference for the flat ones.
3. **Lining up.** Its face is made parallel or square to the model, its sides turned to follow it and put level with its end, only as far as the scan's roughness there allows; otherwise the angle is said and the user can still ask for it.
4. **Depth.** A block reaches from its face down into the model until all of it is inside, following a curve, and never out of the other side. A pocket goes from where the model's surface is to the face the scan shows. The depth is taken at the middle.
5. **Typed sizes** replace the measured ones, which are kept beside them. In mm they follow the real size, so the model is outdated when that changes. Whether a shape fits is always judged as measured.
6. **Doubts** are said, not hidden: a detail lower than 4 × the roughness beside it, or less than 12 × across, has unreliable sizes; a rounded dent with no flat face; a match under 70%.

Details are applied one by one in the order they were made, after the parts of the search, and each is worked out again from its marked area at every build, so it follows the parts it stands on. `shapes/details.json` has what was said of each, and a file beside it the faces marked and where they are.
Another search leaves them. On another mesh of the same cameras (cleaned again, or edited) the area is looked for where it was: at least 85% of it has to be within the tolerance and face the same way. Else, or with other cameras, the detail is not used, and is listed with the reason.

On the made-up solids of the tests (noise 0.15% and 0.3%) the right kind is suggested and sizes come out within 0.5 on an object 100 across; a bar on a plate comes out 4% short, as its ends are rounded off.

**By hand** (`shapedetail.by_hand`), for what the scan is too weak to show. All sizes are typed and nothing is fitted: a round, rectangular or slotted (round ends) hole or bump of exactly those sizes, labelled as typed.
Its place is the middle of the marked area on the model's surface, its direction the surface's there; a longer side follows the mark, or the model's own directions. Its side is the scan's when it
shows it clearly: the marked area is higher or deeper than 4 × the roughness beside it. Otherwise the user says hole or bump. A fainter clue was tried and dropped: over one of the pump's screw holes it said *bump* for 9 marks in 45, and never *hole*.

### Real sizes for the parts the app found

`shapeedit.py`. `shapes/edits.json` has, per part, the sizes typed with their unit, which end stays, and the part as it was measured. The search's own result is not changed; the sizes are applied at every build, after tidying up and before the details.

- **Which end stays.** The first of these that sets one end apart: it rests on another part (or is a hole's open mouth), it is level with the face of another part, it is on a face the scan shows. One end always stays, never the middle; when nothing tells them apart it is the first in the list. The user can choose the other end.
- **What goes along.** A part that ends at the moved end or face moves with it, or gets longer when its other end rests elsewhere, unless that length was typed. A diameter changes about its axis, so parts on the same axis stay on it. Details are measured against the model as measured,
  so an edit never changes what they are, and are then placed on the model with the typed sizes.
- **Coming loose.** The solid is worked out before it is built: more than one piece, a part that touches nothing or a cut that cuts nothing is said, with its name.
- **Another search, tolerance or mesh.** For the same search the part is known by its id. Otherwise, with the same cameras, it has to be of the same type and side and share at least 75% of its volume with the one the sizes were typed for, clearly more than any other. The list then asks the user to
  check it. Else the sizes are not used, and are listed with the reason until they are removed.

The distance from the scan is measured to the model with the typed sizes, so a size that disagrees with the scan shows there.

**Not yet:** moving or turning parts, cones and free forms, STEP or OpenSCAD files, and joining areas of the scan to the model as they are.

## Failures, warnings and logs

Every stage (`mg <stage>`, `mg run`, or the UI) runs through one wrapper (`pipeline.py`):

1. **Pre-flight checks** refuse to start on known problems: missing or *stale* inputs (e.g. masks
   older than the keyframes, a mesh built from an older SfM), missing OpenMVS / Docker daemon /
   image, not enough disk for the depth maps (estimated per resolution level), low RAM, unreadable
   video. `mg check WORK` runs them alone; `--force` overrides. A stage is stale when an input it
   used is newer than its output: keyframes for mask and SfM, the cameras for MVS, the cameras, masks
   and raw mesh it used for clean, and so on down. SfM counts the masks as an input only when it ran
   with `--mask-sfm` (its manifest's `masked_features`), so new masks then outdate SfM and everything
   after it; without it they outdate clean and texture only.
2. **Quality gates** after each stage turn silent bad results into warnings or failures with a hint:
   too few / blurry keyframes, camera barely moving, empty or background-grabbing masks, poor or
   partial SfM registration, high reprojection error, stretched or implausible focal length,
   disconnected models, a broken camera path (below), near-empty meshes, cleanup removing
   everything. `--strict` fails on warnings.
3. **Termination**: the pipeline stops at the first failing stage and marks the rest *skipped*.
   Cancel/Ctrl-C/SIGTERM unwinds cleanly (OpenMVS containers are named and killed, partial depth
   maps removed); a watchdog kills OpenMVS steps silent for `--idle-timeout` minutes; exit codes
   from OpenMVS are explained (out of memory, segfault, disk full).
4. **Logs**: each run writes the complete output, including COLMAP/OpenMVS native output, to
   `work/logs/<time>-<stage>.log`, plus a line in `work/logs/history.jsonl` with status, duration,
   options and diagnostics. `mg logs WORK` shows the last log, `mg logs WORK --list` the history;
   the UI has a failure banner, per-stage log links and a history browser.

Exit codes: `0` ok · `1` failed · `2` quality gate failed · `3` pre-flight failed · `130` cancelled.

### Presets for common problems

`mg presets` lists them; use `--preset NAME` (explicit options still win) or pick one in the UI.

| preset | for |
|---|---|
| `low-texture` | dark / plain / shiny subject on a featureless surface |
| `turntable` | fixed camera, rotating object |
| `blurry` | fast or low-light capture |
| `person` | a person holding still |
| `glossy-desk` | reflective support surface |
| `low-disk` | little disk or RAM |
| `quick-preview` | a fast sanity check of a capture |

All options (and their help) are in `options.py`; `mg <stage> --help` lists the relevant ones.

### The camera-path check

A model can place every keyframe at sub-pixel reprojection error and still be wrong as a whole:
where neighbouring views share too little (a quick pan, a doorway, a close-up in passing), SfM may
put the rest of the walk somewhere else, or build a room twice. So `mg sfm` also checks the path of
the cameras in keyframe order (`camera_path` in the manifest) and warns:

- `camera-path-jump`: from one keyframe to the next the camera moved over **10×** the median step
  between keyframes (`PATH_JUMP_FACTOR` in `sfm.py`). Across keyframes SfM could not place, the
  distance is divided by the number of steps it spans, so a gap alone is never a jump.
- `cameras-far-away`: cameras over **5×** farther from the median centre than the 75th percentile
  of those distances (`PATH_FAR_FACTOR`).
- `cameras-collapsed`: at least **a quarter** of the steps between keyframes are ~0, under
  **1/2000** of that 75th-percentile distance (`PATH_COLLAPSED_SHARE`, `PATH_STILL_FRACTION`): SfM
  put cameras on top of each other and did not recover the motion, whatever the reprojection error.
  Real keyframes a few video frames apart never come that close (the smallest steps of normal
  models are 1/500 to 1/50 of it, the still steps of a collapsed orbit 1e-6 to 1.3e-4). It names how many cameras share a position
  and how many distinct positions are left, and replaces the two warnings above, whose multiples
  would be against a median step of ~0. Seen with `mask_sfm` on an orbit video (the masks are for
  turntables, where the camera stays still) and the global mapper: run SfM without `mask_sfm`, or
  with `mapper incremental` and `matcher exhaustive` (the turntable preset's settings).

They are warnings, like the other gates: `--strict` turns them into a failure that stops the
pipeline. `mg check-cameras WORK` runs the check alone on an existing model (it only reads; exit
code 2 when it finds a break). On real scans: normal orbits peak at ×3–×5 the median step and ×1–×2
the usual distance; the flat walk of issue #49 had jumps of ×12 to ×712 and four entrance cameras
at ×19–×23.

## Several videos

A scan can have up to nine videos, each for a side that the others miss. Each has its own keyframes (`frame_00012.jpg` from the first,
`video02_00012.jpg` from the second), at the pace of the first one, and its own lens, since it can be another phone, another zoom, or
the phone held the other way. Within a video everything is matched as for one alone, and every 3rd picture of one video with every 3rd of
the others: nothing says beforehand which of them show the same side.

**Placed is not joined.** Where two videos share little, a few false matches (the other side of a symmetric object) put every picture
somewhere, at a normal error, and wrong. So a video counts as joined only if (`checks.apart_diag`)

- at least half of its pictures are placed,
- the pairs of pictures that tie it to the others agree with the model: at least 70% of them, and at least 6, and
- the cameras that were there before stayed where they were, within 10% of their usual distance to the object.

If the global mapper's result fails this, the incremental one is tried: slower, and it gets some of them right. If that fails
too, `mg sfm` warns `video-apart`, and in the web app the scan stays as it was.

**What it was tried on.** [NAVI](https://navidataset.github.io), a public set where each object was filmed more than once and the true
camera positions are known, so *right* means that the second video's cameras are within 10% of the distance to the object of
where they really were. 18 pairs of videos of 8 small objects, both filmed separately with the object left in place, each with another
camera (a camera and a phone, or two phones). Up to 110 keyframes each in the first four rows, twice that in the others.

| Second video | Cases | Joined, right | Joined, wrong | Refused |
|---|---|---|---|---|
| Whole orbit, as the first | 18 | 17 | 1 (off by 11%) | 0 |
| Just the missing 120°, and 30° more at each end | 11 | 10 | 0 | 1 |
| The same, 15° more | 11 | 10 | 0 | 1 |
| The same, nothing more | 11 | 8 | 0 | 3 |
| Whole orbit, made darker / turned a quarter / zoomed in 2 times | 3 / 3 / 3 | 2 / 2 / 2 | 1 / 1 / 0 (the pair off by 11%) | 0 / 0 / 1 |
| The object in another place, using only the object (`--mask-sfm`) | 7 | 7 | 0 | 0 |
| The object in another place, using the whole picture | 3 | 1 | 0 | 2 |
| Another object (5 pairs, with and without masks) | 10 | 0 | 0 | 10 |

What this can't support:

- **The partial videos are pieces cut from whole orbits.** The two pieces come from two separate videos, but nobody set out to film
  just a side, with the app's advice.
- **The limits were chosen on these same cases.** In this table the third one (cameras that moved) was judged by the true positions; in
  the app it is by the model there was before.
- **Dark, turned and zoomed are made from good videos.** Different distances were not tried on their own.
- **Small objects on a table, indoors.** No people, rooms or outdoor objects. An object that was moved within the same room was not tried:
  leave it where it is.

## Capture tips

- Orbit 2–3 times at different heights; keep the subject ~60% of the frame.
- Fast shutter (lock exposure, bright even light) beats high resolution: motion blur kills SfM.
- **People:** they must hold still for the whole orbit (sit them down, ~40–60 s). Breathing and
  hair still blur detail; for moving subjects you need a multi-camera rig.
- Avoid shiny, transparent and featureless surfaces for the `mvs` path; try `vggt` or 2DGS there.
- **Rooms:** walk slowly through doorways and keep part of the room you are leaving in view while
  you turn; avoid quick pans and close-ups in passing. Otherwise the camera path breaks there
  (`camera-path-jump`).

## Lessons baked into the defaults

- **Single focal length.** With COLMAP's `OPENCV` model (separate fx/fy) GLOMAP converged, on one
  of two identical runs, to fy/fx = 1.12: 0.36 px reprojection error, but a vertically stretched
  model that no longer matched the masks, so carving deleted the subject. `RADIAL` fixed it
  (f = 749.1 px vs. 746.7 ground truth); `mg sfm` warns if fx/fy diverge.
- **Low SIFT threshold.** A black mouse on a white desk gave ~200-300 SIFT keypoints per frame
  with COLMAP's default `peak_threshold` and only 45/92 frames registered; 0.0015 gives ~5k and
  registered 92/92. (COLMAP 4's ALIKED+LightGlue would be better still, but the pycolmap PyPI
  wheel is built without ONNX.)
- **Keep the better mapper.** When GLOMAP registers too few frames the incremental mapper is tried
  too, and the model with more registered frames wins (it can be worse: 2/92 on that clip).
- **Ground plane only when it is trustworthy.** A featureless desk yields almost no sparse points,
  so RANSAC on SfM points found a "plane" through the subject. The plane is fitted on mask-
  background points of the dense cloud and rejected unless the subject sits above it (a few points
  below are tolerated: reflections in a glossy desk reconstruct as geometry under the surface).
- **Salient-object masks are not view-consistent** (a background box or the pedestal is "subject"
  in some frames only). Carving votes across views (`--bg-tolerance`, default 15%) instead of
  trusting any single mask.
- **A few bad masks still punch holes into the subject.** After carving, each carved patch that
  is enclosed by kept surface, small (`--fill-holes`, default 5% of the subject's area; 0 turns
  it off) and only disputed by the masks (background in at most half its views on average) is
  put back from the raw mesh. Real gaps, e.g. between arm and body, are background in most views
  and stay carved. Holes the raw mesh never had geometry for are not filled.
- **Thin or separate parts are missed again and again** (ears, wheels), a little over the 15%, and are cut
  off. Clean measures what 25% would bring back, attached to the subject, as a share of what is kept
  (`gentler_gain`). From 12%, the app suggests **Carve gently**, if that is at least half of all the
  doubtful parts attached to the subject (`gentler_share`). Of a stool under a shoe that some masks include,
  most is still to come at 25% (12% of it is back); of a toy's wheels and ears, 76% is back. Tried on 7 scans,
  only one of which had lost parts. The default stays: on the others a higher one brings back no part of the
  subject, and from 35% pieces of the room.
- **3D printing (`mg export WS print`, the Export window)** needs one closed, upright, real-size solid
  that balances, which a scan is not. The export makes one (Z-up, at the scan's real size when one is set, else scaled to `--print-height` mm,
  bottom 2% flattened) and
  rebuilds it on a ~0.3 mm voxel grid: inside is what a flood fill from outside cannot reach, so
  surfaces that cross each other (a lid cutting through the scan made 2,483 crossings on a
  test scan, and a 6x8x10 cm head "weighed" 18 cm3) cannot confuse it, and walls thinner than
  `--print-min-wall` (0.8 mm) are thickened. `--print-mode auto` closes openings with smoothed
  lids (solid), unless they would invent more than a third of the surface, as for a face filmed
  from the front only: then it prints the scanned surface as a `--print-shell` (3 mm) shell
  instead of a cone-shaped guess. A scan only measured the outer skin, so material is only ever
  added behind it (`--print-shell-side inward`, the default; growing both ways moved a face's
  surface 0.83 mm off the scan and melted the eyes, inward keeps it within 0.19 mm). Which side
  is "behind" comes from the cameras: rays from the real camera positions hit the visible
  surface from the front (98-99.9% on real scans); geometry alone gets a face mask backwards. When the centre of mass is not over the model's own base,
  `--print-stand auto` adds a 2 mm disc under it. Whatever is left (invented share, stand,
  thin walls, pieces, overhangs) is reported on the clean card, in the Preview's print check
  and in Export, each with the option that changes it. Without a support plane, "up" is the normal of the
  camera orbit, ~10 degrees truer than the mean camera up-vector on a partial hand-held orbit.
- **OpenMVS quirks:** relative image paths resolve against the working folder (so it is set to
  `mvs/`), OBJ export segfaults (PLY + texture PNG is used), bow-tie vertices crash the texture
  atlas (cleanup removes them), and Ubuntu's `_FORTIFY_SOURCE=3` aborts `DensifyPointCloud`.
- **Open3D 0.20's TSDF integration** silently produced empty volumes here, so TSDF fusion is
  implemented directly.

## Tested

On a synthetic Blender orbit (960×540, 180 frames, pause + speed changes, floor and clutter) on
an 8-core laptop CPU without a GPU: 45 keyframes → 45/45 registered (0.32 px) → ~28k-face
textured subject with floor and boxes removed, ~6.5 min end to end (masks 1.2 min, OpenMVS 4–5 min).
On a real 17 s 4K/60 phone clip of a black mouse on a white desk (rolling camera, subject
leaving the frame for ~1 s): 92 keyframes, 92/92 registered (0.87 px), textured mouse with desk
removed, ~9 min on the same CPU. Dark glossy flanks still have holes — the classic-MVS limit;
that is the case for `vggt` / 2DGS on a GPU.
Not yet tested here: the VGGT network itself (needs the 5 GB weights; its post-processing is
unit-tested) and 2DGS training (needs CUDA; the exported dataset was checked against the legacy
COLMAP binary layout the 3DGS-family loaders read).

## Tests

```bash
pytest                                                 # unit tests (synthetic cameras/meshes)
blender -b -P tools/synth_orbit.py -- /tmp/orbit       # synthetic orbit for end-to-end runs
ffmpeg -framerate 30 -i /tmp/orbit/%04d.png -pix_fmt yuv420p orbit.mp4 && mg run orbit.mp4 work
```
