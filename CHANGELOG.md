# Changelog

Versions follow [semantic versioning](https://semver.org): while it is 0.x, a minor version
(0.2.0) can change behaviour or options; a patch version (0.1.1) only fixes things.

To release: set `version` in `pyproject.toml` (the only place it is written), move the
Unreleased notes under a heading with that version and the date, commit, then
`git tag -a vX.Y.Z -m "motiongrammetry X.Y.Z"` and push the tag. `./install.sh update` builds
the image with that version, and the About page and `mg --version` show it.

## Unreleased

- **Free the disk space of earlier versions:** `./install.sh cleanup` removes the versions of the app that updates replaced, up to about 11 GB each, after asking. `./install.sh update` now says when there are any.
- **Choose a scan's thumbnail.** In a scan's ⋯ menu, **Choose the thumbnail…** puts a frame over the 3D view: turn, pan and zoom the model until it looks right, then **Use as thumbnail**. Later runs don't
  replace it, and **Automatic** goes back to the picture the app takes by itself. On a phone it is in the scan's menu.
- **Send a smaller video for a quicker result** (#96). Wherever you upload a video there are two choices: **Original**, always selected at first, and **Fast**, which your phone or computer makes smaller before sending it
  (1280 pixels, 30 pictures a second): quicker to send and to build, less detail. The scan shows **Fast version** by the video's name. If the device can't make it, the original is sent and the page says so.
- **The sound of a video stays on your device**: it is never used, so Original is now sent without it (MP4 and MOV files). The pictures are exactly the same.
- **An upload can be cancelled** while it is being sent, on the phone and on the computer.
- **On a phone, the first screen shows the app's logo** beside its name.
- **Type the real sizes of the parts in the clean model** (#88). In the **Model** tab, choose a part and press **Change sizes…**: diameter and length of a cylinder, diameter of a sphere, the three sizes of a
  block. Empty means as measured, the measured size stays beside yours, and one tap puts it back. The new part is drawn see-through before you build. When a length changes, the end that rests on another part
  stays, marked with a white ring, and you can keep the other one instead. What touches the end that moves goes along with it, and the app warns before you build when a part would come loose. Your sizes stay with the scan: after another search or a changed mesh they are used only
  for the same part in the same place, else listed with the reason.
- **Add a detail the scan is too weak to show** (#88), such as a small screw hole: mark where it is, press **Type all its sizes…** and give the sizes of a round, rectangular or slotted hole or bump. It is labelled as typed, not
  measured from the scan. Whether it goes in or stands out comes from the scan when it shows it clearly; only where it doesn't, the app asks you.
- **Find shapes: the main button stays in reach** on a phone and in a long panel, and adding a detail on a phone is two short pages, **Where** and **What**.
- **Fixed:** in the **Layers** box, the number of triangles of a model could go missing when it was ticked while the scan was still loading.
- **Add the details that matter to the clean model** (#88). In the **Model** tab, take an area that is left over or not in the model, or mark your own on the scan with a brush
  (**Add a detail…**), and say what it is: a flat rectangle, a flat circle, part of a cylinder or part of a sphere. The app proposes the best match and says why the others don't fit. It makes a clean
  block, pocket, peg, hole, cylinder or sphere of it, lined up with the model where the scan allows it, and shows it on your scan before you add it. Whether it adds or cuts comes from the scan.
  Sizes are as measured, with their ±, or as you type them. When no clean shape fits, or a detail is barely bigger than the scan's roughness, it says so. Details are listed with the
  other parts as **yours**, can be left out, changed and removed, and stay with the scan when you build again, find the shapes again or the mesh changes.
- **Find shapes: no more blocks made of the flat strips of a round body** (#88), as a strict search could propose, every block's size is shown, and a ring found as two halves that lean apart is no longer
  left tilted when the scan can't tell. Models built before this have to be built again, and shapes found again.
- **Build a clean model from the shapes** (#88, second part). **Find shapes** has a second tab, **Model**. It proposes which cylinders, spheres
  and blocks make the object and whether each is added or subtracted; what is uncertain is proposed as left out, with the reason, and you can take each part in
  or out (whether it adds or cuts comes from the scan). The part you choose is previewed see-through on the model, with all of it in view. **Build the model** makes one closed solid of them, says how far the scan is from it, colours the scan by that distance and lists the areas that are not in
  the model. Shapes are tidied up first (made parallel, square, equal, on one axis, or joined) only where the scan leaves it open; the
  list says by how much, with the measured value, and it can be switched off. The model is kept beside the scan, whose mesh is not changed, says when it is out of date, and
  comes out as an STL at the real size, from there or from **Export…** (**Model made of shapes**). In a terminal, `mg shapes --build`. New dependency: manifold3d (Apache-2.0).
- **The ± of a shape's diameter is more honest** (#88). It was too small: on solids of known size the true diameter was within it only about half the time, now about
  9 times in 10. Shapes found before this have to be found again.
- **Find shapes: what a man-made object is made of, measured** (#88, first part). In the Preview, **Find shapes** in the Layers box looks
  for the flat faces, cylinders and spheres of the scan, colours them on the model and lists their measurements, each with its fit error, and
  how they lie to each other (parallel, square, same axis). Lengths are in mm once the scan has its real size, else relative to the object's size;
  setting the size later changes the numbers, with no new search. It says how much of the scan the shapes match, how much a nearby
  shape absorbed and how far off it is, and what is left over, whose areas can be chosen one by one and seen in the photos.
  A scan that shapes don't suit, such as a plant, is told so. The mesh is never changed, and the same scan gives the same shapes every time.
  On a phone it is beside **Real size**; in a terminal, `mg shapes`.
- **A scan can have its real size** (#87). In the Preview, click the new size line in the Layers box, then two points on the
  model, and type the distance between them. The line then shows the model's size in mm or m, two clicks measure any distance, and every
  export is at the real size, 3D prints included (GLB in metres, the others in millimetres; the COLMAP cameras are not scaled). A height typed
  in Export, or `mg export --height`, still wins and the window says so. Re-running SfM outdates the size, and the app says so. On a phone it is
  beside **Which way is up**.
- **The app has a phone layout** (#71). On a narrow screen, or a phone held sideways, the same pages
  adapt; on a computer nothing changes. It opens on your scans, each with a line on how it is going, or
  what it needs from you. **New scan** films with the phone's camera or takes a video, shows how much is
  sent and how long is left, and goes on by itself if the connection drops.
  A scan has three tabs, **Progress**, **3D** and **Photos**; Progress says what is running, asks when a
  step needs an answer, and has every step's options, Assisted or Manual, under **All steps**. ⋮ has
  Export, Film again, Duplicate, Delete, Help and About. The windows slide up from the bottom. Editing
  still needs a bigger screen, and says so.
- **3D and Photos work by touch on a phone** (#72). In 3D, one finger turns the model and two move and zoom
  it. A row at the bottom chooses what is shown, one layer at a time, and the button beside it has the look
  and which way is up. The model opens alone; a button shows where you filmed from, and a tap on a camera
  opens its photo. Photos fill the
  screen: swipe for the next, pinch to zoom, drag to move, with Photo, Subject and Mask and a strip of
  thumbnails under them. The camera path's map moves and zooms the same way, and a tap opens a photo. Each
  view says once what the fingers do. The mouse and the keys work as before.
- **Carve gently is suggested when Clean cut off wheels, ears or other parts** the masks missed in some
  pictures (#86). It stayed silent when a lot of real background was removed too.
- **New layers show up in 3D while a run goes on,** without reloading the page. They were missing when the model
  before them was still downloading, or when the connection was gone just as a step finished.
- **On a phone, the video is checked while you are still by the object** (#73). When the upload ends, the computer starts by
  itself, places the cameras and says in a few minutes whether the capture is good. A good one goes on to the full model.
  If a side is missing or the pictures don't connect, it shows where from above and waits: **Film again** or **Build it
  anyway**. If there is too little to build from, it says why and what to do differently. It goes on with the phone locked
  or the page closed. Filming only one side, or an object that turns, is fine when you say so. Manual starts nothing by itself.
- **Another video can fill a side that is missing** (#74). When the capture check finds a side missing, the phone offers **Film just
  this side**; **Add a video** is also in a scan's menu, on the computer too. The computer places the cameras of all the videos
  together. If they join, the scan has both and the check looks at all of it again; if not, it says so and the scan stays as it was,
  with its model. **Videos** in the menu lists them and takes an added one out. On the command line: `mg frames VIDEO WORK --add`
  and `mg mask WORK --keep`. Scans with one video work as before.
- **The app can go on a phone's home screen**: **Add to Home screen** or **Install app** in the browser's
  menu gives it an icon, and from there it opens full screen, without the address bar (Help → *On a phone*).
- **A new icon**: a cube whose two front sides are an M, on the home screen, in the browser's tab and beside the
  app's name.
- **An upload that is interrupted goes on from where it stopped** (#70), on a phone and on a computer. If the
  connection drops, the network changes or the phone locks, the page says that it is waiting and goes on by
  itself. If the page was closed, or the app was restarted, the scan says how much has arrived ("Upload stopped at
  45%"): choose the same video again to continue, or **Discard** it. Another video is never mixed with it, and the
  video a new one replaces stays until the new one is complete. What nobody continues for 7 days is removed.
- **Remove only a scan's video** (#70), in its ⋯ menu (⋮ on a phone), once the keyframes are made: it shows the size,
  what it really frees and what is lost first. The results stay.
- **On a phone, pull down to reload the page**, from the top bar or the top of a list, also when the app is
  opened from the home screen.
- **On a phone, a pinch or a double tap no longer zooms the page**, which pushed its bars off the screen: only
  the 3D view, a photo and the camera path's map zoom.
- **On a phone, the buttons under the picture in Progress no longer jump** as a scan opens: a tap could miss.
- **On a phone, the list of scans scrolls when the swipe starts on a picture**; in recent Chrome it did not move.
- **On a phone, the bottom bar and New scan no longer go off the screen**: the page is now fixed to what is
  visible, instead of to a height that can lag behind the browser's address bar.
- **The Scan page fits windows from 700 to 1100 px wide**: it stacked its parts, so the page scrolled and
  the top bar went with it. It now keeps the same layout as in a wide window.
- **Requests from other websites are refused** (part of #70): the app answers only when opened as this
  computer (localhost, or an IP address) or as a name you allow, and takes changes only from its own
  pages (or from no page, such as curl). To open it as another name, e.g. from your phone through
  `tailscale serve`: `./install.sh --allow-host my-pc.example.ts.net` (remembered; `none` forgets), or
  `mg ui --allow-host NAME` / `MG_ALLOW_HOSTS`. Opened as any other name, it says how to allow it.
  docs/install.md has a new section, **Use it from your phone**.
- **A video that doesn't fit is refused before it is uploaded** (part of #70), saying how much is needed
  (the video and 1 GiB to process it) and how much is free, and no empty scan is left. An upload that
  fails on the way leaves no partial file, and one with no size is refused instead of being saved as an
  empty video.
- **An unchanged model is not downloaded again** (part of #70) when you open a scan or the editor again:
  the browser keeps it and asks whether it changed. The server now answers in HTTP/1.1, without which
  Chromium never asked, so the app's bundled scripts and thumbnails are kept too.
- **Deleting a scan no longer takes its duplicates' video** (part of #70): a duplicate gets the uploaded
  video as its own (a hard link, no extra space). Duplicates made before get theirs when the original is
  deleted or its video is replaced; if that can't be done, nothing is removed. The delete window's
  "frees" leaves out a video that another scan keeps, and names the scans it is kept for.
- **The 3D preview's display chooser and view options are in the Layers box** (part of #26, and #27's
  button name): the four display modes are small spheres, each drawn in its own style, at the bottom
  of Layers; click one (the shown one has a ring) or press W to cycle. The orientation button is an
  icon at the right of the spheres, "Orientation & origin" on hover. Point size and Highlight holes
  sit in a **View options** line that folds to one line and remembers it; Point size shows only
  while the sparse points or the dense cloud are on screen, and a blue "holes" on the folded line
  says Highlight holes is on. The separate Display box and its drop-down are gone. The box keeps
  one width whatever is open or ticked (long lines wrap; the holes count is short, the full
  sentence on hover). The editor has the same box, top left over its 3D view, in place of the
  side panel's Display drop-down and "highlight holes": in Sculpt the spheres (W) and Highlight
  holes, in Paint "Show texture unlit"; it remembers its display apart from the preview's.
- **A keyframe player under the 3D preview** (part of #26): the strip's header has first, previous,
  play / pause, next and last buttons and the position (`12 / 60`); on the 3D model, ← → step
  through the keyframes and Home / End go to the first and last. Each step selects the keyframe,
  scrolls it into the strip and flies to its camera, as a click does. Play shows 2 keyframes a
  second and stops on the last (play again starts over); moving the view, a player key or button,
  another tab, another scan, orienting or hiding the page pauses it. A keyframe SfM didn't place
  is still selected, with "no camera for this frame", and the view stays. The keys reach the
  player after a click anywhere in the strip (its scrollbar too), on a tab or on the mask overlay
  checkbox. Each thumbnail's tooltip says what a click and a double-click do, in place of the
  strip's hint line.
- **Arrow keys switch tabs only when the tab was reached with the keyboard** (Tab): after clicking a
  tab with the mouse (Run / Preview, 3D model / Frames & masks, Sculpt / Paint…), ← → and Home / End
  are the page's again (they step the keyframes) instead of switching to the next tab.
- **The 3D preview moves as the editor does** (part of #26): in the Scan page's preview, the editor
  and the Export window's preview, left- or right-drag turns, middle-drag pans, the wheel zooms,
  and Space held + left-drag pans (before, the preview panned with right-drag and zoomed with
  middle-drag, and Space + drag panned only the editor's flat texture). Space neither scrolls the page nor presses a button
  while the pointer is over a 3D view, and does nothing while typing in a field. The editor no
  longer cuts the model when you zoom in close: its clipping planes follow the camera, as the
  preview's do since #22. Each view keeps its own starting angle and frame button.
- **Outdated results stay in the 3D preview, marked** (part of #26): a layer made before an earlier
  step changed (new masks for an SfM that used them, new keyframes, a re-run SfM) is no longer
  hidden. It stays in the Layers list, dimmed, with a clock icon whose tooltip says what changed and
  where to re-run from ("made before the masks changed: re-run from SfM"). The preview opens on the
  most advanced result (the edited model, else the textured model, the clean mesh, the raw mesh,
  the dense cloud), outdated or not; when that one is outdated a line under the list says so.
- **One short style for warnings, at every step of Assisted and in Manual** (part of #49): every
  warning, suggestion and result on the Scan page is now the same note: an icon, a title of a few
  words, one short line, the buttons (1-3 words: "Thorough solver", "Try HQ masks", "Continue",
  "Stop"), and one **Details** toggle, closed, with the full message and hint. Manual's stage cards
  and step pages, the failure banner and **Check** use it too; the CLI and the logs keep the full
  messages. Every diagnostic code and advice item has its short form (a test fails if one is
  missing or too long), and an advice item's Details hold the diagnostics it explains, so the same
  problem is no longer said twice (Find the subject said it three ways). Every fix first shows a
  short confirmation in the page (the settings from → to, the steps it re-runs, roughly how long),
  then sets the step's options and re-runs.
  **A broken camera path** (Place the cameras) is such a note, with **Continue** (which says first
  what runs next, how long and the likely defect), **Stop** (nothing runs) and **View path**: the
  path large, over the page, drawn from the scan (the cameras from above with the breaks in red and
  far photos in orange, the keyframes as a strip with a marker at each break, or for a collapse the
  cameras stacked on the same spots). Pointing at a camera shows its keyframe, thumbnail and what is
  wrong with it; pointing at a break marks its two keyframes; arrow keys step through the
  keyframes; wheel and drag zoom and pan; a click opens the keyframe in the Frames viewer. Assisted
  runs now stop after SfM on these warnings instead of going on to the raw mesh, clean and texture;
  Manual runs every ticked step.
- **sfm says plainly when the cameras collapse onto each other** (part of #49): an SfM run can put
  many cameras on top of each other (seen with `--mask-sfm` on an orbit video: 60 cameras at 23
  positions, at a normal 0.57 px error). The camera-path check reported it as dozens of path breaks
  with absurd multiples (×538416…) and doorway advice. Now, when at least a quarter of the steps
  between keyframes are ~0 (under 1/2000 of the usual distance of the cameras from their centre),
  it gives one warning, `cameras-collapsed`: "N of M cameras sit on top of each other (only K
  distinct positions): SfM did not recover the motion", with advice that fits: not a filming
  problem; `mask_sfm` is for turntables (camera fixed); run SfM without it, or with the incremental
  mapper and exhaustive matching. The assisted advice offers that re-run, `mg check-cameras`
  says the same (exit 2), `--strict` stops the pipeline.
  For an ordinary break, the advice now says to try the incremental mapper with exhaustive matching
  first (it fixed the break on the orbit scan, where the defaults broke 3 runs out of 3), and the
  assisted run offers that re-run; filming again comes after.
- **A check on the camera path in sfm** (part of #49): an SfM can place every keyframe at
  sub-pixel error and still be wrong as a whole, with part of a walk placed far away or a room
  built twice, where neighbouring views shared too little. `mg sfm` now follows the cameras in
  keyframe order and warns, on the stage card, in the log and in the assisted run's advice, when
  the camera moved over 10× the median step from one keyframe to the next
  (`camera-path-jump`, naming the keyframes and the multiple) or when cameras sit far from all the
  others (`cameras-far-away`), with capture advice: walk slowly through doorways, keep part of the
  room you are leaving in view while you turn, no quick pans or close-ups in passing; for an
  object, a steady orbit. `--strict` makes it stop the pipeline. `mg check-cameras WORK` runs the
  check on a scan's existing SfM model, reading only. Help's troubleshooting and filming tips say
  the same.
- **New masks outdate an SfM that used them** (part of #14): with `mask_sfm` (`--mask-sfm`, the
  turntable preset), SfM matches features inside the masks only, yet re-running the masks left it,
  MVS and the meshes marked up to date. Now the cameras count as stale when the masks changed after
  an SfM that used them, and so does everything after: the stage cards, `mg check`, the Export
  window's stale marks, pre-flight ("the masks changed after sfm ran with them") and **re-run from
  here** on the masks, which now ticks SfM and MVS too, as does the assisted advice to try another
  mask model. An SfM run without masks is still left alone by new masks (only clean and texture).
- **Help on every page** (part of #23): a **?** button at the right of the top bar on Scan, Edit
  and About, or the `?` key, opens a short help for what the page shows now (Scan: Assisted, Manual,
  the 3D model or Frames & masks; Edit: Sculpt or Paint), with **Read more in Help →** to the
  matching section. Esc closes it. The pages' hints have one small, muted look; the ones shown every
  time (the Preview's key reminders, the keyframe strip's, All steps' intro, "only Stop does", the
  texture layout's) can be closed with their ✕, and the help window brings them back. The editor's
  long mouse and keys text at the foot of its side panel moved into that window.
- **Export from any page** (part of #23): **Export…** is in the top bar next to the scan, on Scan,
  Edit, Help and About, and in each scan's ⋯ menu. It opens the same Export window as before (the
  contents, formats, sizes, downloads and remembered settings), which the assisted run's last step
  still opens too. A scan with nothing to export yet says so and points to Run. On Edit, with
  unsaved edits, the window says that it exports the saved files only. The Preview tab's Export side
  panel is gone: the 3D view takes the whole width (the orientation tools still open in a column on
  the right while you orient). What the panel showed is in the window: what the scan has ready and
  its folder on disk at the foot, and the 3D print check under the 3D print row. Its "Open in
  editor" button is gone too: use Edit in the top bar. A ready file has an eye next to it that shows
  that file in the window's 3D view at once, without making it again (not for outdated files, nor
  for OBJ, cameras or a cloud too big to show). The eye is the first of the app's icons from Tabler
  Icons (MIT), bundled with the app.

- **One control for tabs and modes** (part of #23): Run / Preview, Assisted / Manual, 3D model /
  Frames & masks and the log's Live / History on the Scan page, and Sculpt mesh / Paint texture and
  3D / 3D + texture / Texture on the Edit page, are one control. Sculpt mesh / Paint texture are now
  tabs like Run / Preview, in the same bar under the top bar (no longer in the side panel, where
  they scrolled out of sight); the modes inside a page are a
  row of options with the chosen one raised and underlined. The keyboard works on all of
  them (Tab to reach one, ← → to switch, Home / End), and screen readers hear them as tabs. The
  editor's mode is kept in the address (`?mode=paint`), so a reload stays in Paint.

- **The app draws its own scrollbars** (#53): every scroll area on Scan, Edit, Help and About, and
  the scan chooser's list, has the same thin scrollbar in the app's colours, in every browser,
  instead of the browser's own (wide and light in Chrome on Linux, different in Firefox). The thumb
  brightens on hover and can be dragged; clicking the track scrolls by a page. The wheel,
  trackpad, touch and keyboard scroll as before. The top bar never moves: on Help and About the
  text scrolls under it, and there is no overscroll bounce any more.

- **Choose the scan from the top bar** (part of #23): the scan chip at the top right opens the
  list of scans on every page, with thumbnails, the stages done and the last run. Picking one
  opens it on the Scan page, switches the editor to it (asking first about unsaved edits), or, on
  Help and About, makes their Scan and Edit links lead to it. The Scan page's left bar and the
  editor's own scan dropdown are gone, so both pages are wider. **New scan…** is at the foot of
  the list. Each scan has a **⋯** menu with **Duplicate…** and **Delete…** (on every page) and, on
  the Scan page, **Upload a video…** / **Replace the video…**. The New scan window only makes new
  scans: uploading with no name typed no longer puts the video into the selected scan (that is
  the scan's own Upload / Replace the video now).

- **Pages renamed, one top bar** (part of #23): **Generate** is now **Scan** and **Edit & paint**
  is now **Edit**, in the top bar, the buttons, the advice, Help and the docs. The top bar is
  written once (`topbar.js`) for every page instead of being copied into each. The current scan's
  name no longer trails the page names as "· shoe": it has its own chip on the right, marked
  "scan". Help and About show the scan you last opened there, and their Scan and Edit links go
  back to it.

- **Closing holes round a stray face makes no pillow**: a face (or a short strip of faces) left
  inside a hole, joined to the rest only at its corners, was taken for a hole of its own. Close
  all holes and the Cut stroke's cap gave it a lid that was the same face turned over: a pillow,
  which crashes texturing, and counted it as a closed hole. Now that stray face gets no lid: when
  the hole round it is closed it is removed and the lid covers its spot, and the editor says so.
  Sanitize's Close holes no longer counts it as a hole either. A face on its own, touching
  nothing, is left as it is. Ordinary holes close exactly as before.

- **Holes at a busy vertex are found and closed**: finding the holes gave up after turning
  through 64 faces around one vertex. A hole whose rim passes a vertex with more faces than that
  (the pole of a fine sphere has 80; a fan can have thousands) was not found, so Close holes,
  Close all holes and Cap left it open. Now it works whatever the number of faces, at the same
  speed (about 0.45 s on a 2M-face mesh). Holes it already found come out exactly the same.

- **Hand-drawn seams and solidify skip NumPy's slow hash**: NumPy 2.3+ answers `np.isin` and a
  plain `np.unique` with a hash table, about 20x slower than sorting on large integer keys. #40
  fixed this for the mesh check. Now the texture layout's hand-drawn seams, the print solidify's
  open-edge test, and Restore / the voxel merge sort instead. With seams on a 1M-face mesh, the
  seam lookup takes 0.35 s instead of 0.94 s. On a 1M-face partial scan, the open-edge test
  takes 0.37 s instead of 0.49 s. Results are exactly the same.

- **Close holes is faster**: Sanitize mesh's Close holes (and the editor's Close all holes / Cap)
  sorted each lid's triangles into inside and outside one at a time in Python, with a numpy call
  per triangle edge. A hole with a fine rim gets a lid of up to 80,000 points, so on the 1M-face
  test mesh that was ~480,000 calls for two holes. It is now done in one pass over all triangles.
  Close holes takes about 2 s instead of 4-4.7 s on that mesh (2M faces once fixed) and 0.3 s
  instead of 0.9 s on a 240k-face one. The lids come out exactly the same.

- **Saving keeps the right face of a pillow**: a "pillow" is one triangle stored twice, wound both
  ways. The editor's save and the clean stage dropped one copy but kept the first, and after editing
  that is often the copy wound against its neighbours, so the saved mesh had flipped faces (the mesh
  check before Paint / Texture my edits reported them). They now keep the copy wound like its
  neighbours, as Sanitize mesh does; texturing an older mesh drops the same faces.
- **One lock file**: `uv.lock` was out of date (version 0.1.0, no scipy) and nothing used it; CI and
  the install guide use `requirements-lock.txt`. It is removed and ignored, so `uv run` no longer
  leaves a changed file behind.
- **Version of a checkout**: run from a git checkout, `mg --version` and the About page add the
  branch (`0.2.0-fix-some-bug`, or `-main` past a release), so a local instance says which code
  it runs; installed copies and the Docker image show the plain version.
- **GitHub icon** in the top bar: it was drawn from a mistyped copy of the logo (a misshapen ear
  and head); it is now GitHub's own mark, kept once in `topbar.css` (#20).
- **CONTRIBUTING.md and a pull request template**: a branch per change, a local instance to try
  it, and a list of what the approver has to validate before the merge.
- **Mesh check and Sanitize mesh**: Paint, **Texture my edits** and **Carry the texture over** now
  check the mesh first and say what would break or spoil texturing (opposite-winding "pillow"
  faces, bow-tie vertices, non-manifold edges, degenerate faces, pieces that flatten to no area,
  flipped faces), how much of the mesh it is and the fix (#12). The sculpt editor's new
  **Sanitize mesh…** shows what the check found and repairs what you tick: degenerate and
  duplicate faces, non-manifold parts, small loose pieces, orientation and normals, holes up to a
  size, unreferenced vertices, and reports self-intersections. Each fix shows how long it takes on
  this machine for this mesh; they run as one undo step and say what they changed (#29).
- **Mesh check, faster**: on a million-face mesh the check takes about 6 s instead of 27 s, and
  removing degenerate and duplicate faces 1–2 s instead of 19 s, with the same results.
  NumPy 2.3+ finds distinct values with a hash table, which is much slower than sorting on these
  edge keys; the check now sorts, and compares faces by one number each instead of by rows.
- **Sanitize mesh, Close holes**: a small "hole" whose rim ran around a flap of faces folded across
  it was closed with a lid that repeated the flap the other way. That left pillows and an edge with
  three faces, so the next run took them out, reopened the hole and closed it the same way again,
  and the saved mesh came out with flipped faces. Now the flap goes with its mirror in the lid: one
  run closes the hole, and running the fixes again changes nothing.
- **Self-intersections shown on the model**: Sanitize mesh… listed *Detect self-intersections* among
  the fixes, with a checkbox, though it never changed anything. It is now a line under the fixes:
  how many faces cut through others and in how many spots, and **Show them**, which marks them in
  red on the model and takes the view from spot to spot (◀ ▶, the largest first; Hide or Esc, or
  any edit, takes the marks away), so you can smooth or carve the ones that show as a crease.
- **Upload video…**: with no name typed it replaced the selected scan's video without asking, and
  with an existing scan's name typed it silently replaced *that* scan's video. Now it asks before
  replacing, refuses a name that is taken, and the server refuses a replacement nobody confirmed or
  one during a run; a failed upload leaves the old video whole, and the upload it replaces is
  removed (part of #25).
- **Run times**: a running step showed **1h 00** from the start, and a time left of many hours,
  whenever the browser's time zone differed from the server's (the container runs in UTC). Steps
  are now timed against the server's clock, and OpenMVS run in Docker logs in the host's zone (#21).
- **Old edited meshes and texturing**: a mesh saved before 0.2.0 could still hold duplicate
  ("pillow") or degenerate faces, and "Texture my edits" then died in OpenMVS. The texture step now
  leaves those faces out (from a cleaned copy; the mesh itself is untouched), the pre-flight check
  says how many, and if OpenMVS still fails on broken geometry (`std::out_of_range`, as an abort
  or a segfault) the error names it and says how to fix it (#1, #2).
- **Tests on every pull request**: a GitHub Actions workflow runs the tests on pull requests into
  `main` and after each merge, on the locked versions, and checks they import the checked-out
  code; the tests themselves now stop if they would import another installed copy (#9).
- **3D preview after a run**: a mesh made while the preview was open was cut off when approached,
  and moving around felt wrong until a reload: the view kept the clipping distances and framing of
  what it first showed (the sparse points). The clipping planes now follow the camera, and the view
  is framed again when a re-run SfM moves the scene or the first mesh appears (#22).
- **Adaptive detail and Decimate: Density instead of Detail.** The Detail slider was a share of the
  brush radius, so it depended on the zoom: most of its range did nothing on a normal scan, and 3%
  multiplied the vertices by 10–30. The new **Density** control is a factor of the mesh's density
  where you brush, as it is when the stroke starts: ×1.5 to ×8, default ×2, the same at any zoom or
  brush size. A coarse part gets the same factor of its own density, and Decimate uses the control
  the other way (÷2 is half the vertices). One stroke counts once, however often it passes over an
  area; a new stroke applies the factor again, also after the other tool (×1.5 after ÷4 adds about
  half to what Decimate left). The **Absolute** switch sets a target instead (13% to 800% of the scan's
  typical density) that both brushes aim at, so an area can take as many strokes as it needs. Measured on the shoe, orbit and her_face, the result is within about 25% of the factor. Adaptive detail now works
  only on the surface under the brush (not the other side of a thin part), and one stroke adds at
  most 50,000 vertices and says so. It no longer pauses about half a second each time it adds
  vertices on a dense mesh. It also no longer leaves small cracks, which the save then cut out with
  the faces around them (#13, #4).
- **Texture layout packing**: Rebuild layout, Apply seams and Carry the texture over pack the
  pieces by their outlines instead of their enclosing rectangles, so they nest into each other's
  hollows. The image is about half texture instead of a bit over a third (her_face: 38% to 51%,
  5502x5277 to 4667x4668 at the same detail), so rebuilt textures are smaller (#5).
- **Textures split over several images** (OpenMVS splits one larger than 8192 px): the viewer, the
  editor and GLB exports showed every face with the first image; now each image goes on its own
  faces (and paint goes to the right one). Rebuild layout and Carry the texture over read them
  too, and write one image, lowering the detail if it would pass 8192 px, which the message
  says (#7).
- **Carry the texture over onto closed holes**: new surface (a lid, a merged volume) took the colour
  of the nearest old point, so the shoe's closed sole showed its insole through it, ringed with
  streaks stretched from the rim. New surface now takes a smooth blend of the colours around it,
  fading in from the old surface with no edge (#6).
- **Browser tests** (#8): `tests/browser/` drives the pages in headless Chromium (Playwright, in
  the `dev` extra) against `mg ui` on two small scans built at test time: the top bar and the scan
  chooser on every page, the tabs and modes and what they remember, scrolling at several window
  sizes, the Export window (a real GLB download, the eye, nothing to export, unsaved edits), and the
  editor (a sculpt stroke and undo, Adaptive detail, Decimate, clone, seams, the texture layout,
  carrying the texture over). A test fails on any page error or console error. GitHub runs them on
  every pull request, with a trace of each failure; locally they skip until the browser is
  installed (`.venv/bin/playwright install chromium-headless-shell`, see CONTRIBUTING.md).

### Fixed

- A deleted scan no longer comes back as an empty one, its name taken, when a page was still reading it; and a
  picture being made at that moment no longer stops the deletion halfway.
- **The page's keys after closing the help or Export window**: the help window opened with the `?`
  key, or the Export window opened from a scan's ⋯ menu, left the focus on its hidden ✕ when closed
  with Esc, and kept every key from the page until a click (the editor's tool keys, Ctrl+Z, `W`, the
  arrows). Closing either window now gives the page its keys back at once. (Found by the new browser
  tests.)
- **Edit seams… keeps the piece count**: after Ctrl+Z, and sometimes after a stroke, the line under
  the seam tools lost its "N pieces ·" and showed only the seam edges, as the seams redrawn a frame
  later wrote over it. (Found by the new browser tests.)
- **`mg clean --no-masks` keeps the scene, not a few stray triangles** (part of #49): without masks,
  clean kept the piece with the largest area. A badly placed camera leaves a few huge triangles far
  from the rest, and on a walk through a flat those 7,165 faces won over the 1.87 million-face flat
  itself. Clean now keeps the piece with the most faces, where the depth maps agree. On object scans
  run without masks it now keeps the subject: on two of three test scans the largest piece was
  background behind it. With masks, the small pieces kept are measured against that piece too,
  and a piece of a few large triangles (large area, few faces) is dropped. Object scans cleaned with
  masks come out the same.
- **`mg export --out` into a folder that isn't there yet** (#50): `--out exports/` wrote a file
  named `exports`, and the next export replaced it without a word. Now a trailing `/`, an existing
  folder, or a new name without an extension is a folder: it is made (with its parents) and each
  export goes inside under its own name (`work-print.stl`). A new name with an extension is the
  file, with its missing folders made, and a warning if the extension isn't the export's. A file
  that is already there is still replaced, but the last line says so (`-> … (replaced the file
  that was there)`), and it always names the file written. A path that can't be a folder (inside a
  file) is a clear error before the export starts, not a traceback. `mg export --help` lists the
  rules.
- **`mg export-2dgs --out` no longer deletes a folder that isn't its dataset**: it replaced
  whatever folder `--out` named, as a whole. It now refuses a folder that holds other files (no
  `run_2dgs.sh` from an earlier export), and a file.

## 0.2.0 — 2026-11-02

- **Export**: pick the contents to take out (textured model, clean mesh, 3D print, raw mesh,
  dense point cloud, cameras) and each one's format; several come as one zip. New formats:
  3MF for prints, OBJ for the clean and raw meshes, the dense cloud as PLY and the COLMAP
  camera model. The Preview's file list is replaced by a short summary and the print check.
- **Editor, clone on the model**: copies by place on the surface instead of by texture offset,
  which jumped to unrelated texels at every texture seam; strokes keep their alignment until a
  new source is picked.
- **Editor, texture layout**: **Rebuild layout** cuts the texture again by the model's sides
  (normals on a smoothed copy, an angle and a minimum piece size), flattens the pieces (LSCM),
  packs them and copies the colours across: a scan's 20 000 tiny pieces become a few hundred
  whole parts.
- **Editor, seams by hand**: **Edit seams…** shows the texture's seams on the model; **Cut**
  draws new ones along the mesh's edges, **Join** brushes them away, and **Apply seams** rebuilds
  the layout with exactly those pieces (one that cannot lie flat is cut further, and says so).
  The pieces show in colours as you draw; **Preview** / **Preview texture** show the new texture
  at low resolution without saving; **Undo layout** goes back; the editor updates in place.
- **Editor, mesh density**: **Adaptive detail** (tick box) adds vertices around each dab where
  the mesh is too coarse to shape (longest-edge bisection, no cracks; the stroke and its new
  vertices undo together), and the **Decimate** brush (E) merges edges shorter than the Detail
  size where you brush, without folds, keeping open edges. Saving a sculpt takes about a second.
- **Exports on request**: the pipeline and the editor keep only their working files; GLB, OBJ,
  STL, 3MF, ... are made when asked (Export window, new `mg export`) and reused until what they
  come from changes (then marked outdated). Clean runs and sculpt saves are about a minute
  faster, orientation changes save at once. The print check comes from the last print export;
  the scan's print options are the Export window's defaults.
- **Editor, texture after sculpting**: paint mode offers **Texture my edits** (the texture step on
  the edited mesh, run from the editor) and **Carry the texture over** (no photos: a layout for the
  edited mesh coloured from the nearest point of the old texture; removed pieces go, closed holes
  take the colour around them; also for VGGT scans).
- **Docker**: the container is named after the project, `motiongrammetry` (or
  `motiongrammetry-<folder>` for another data folder), instead of Compose's
  `motiongrammetry-motiongrammetry-1`; a container under the old name is replaced on its next
  start, with no rebuild.
- **Texture my edits on a sculpt**: saving a sculpt that leaves two faces on the same three
  vertices, traversed both ways (a degenerate two-face "pillow"), made the texture step fail with
  `TextureMesh failed (exit -6)` / `std::out_of_range` in OpenMVS's seam leveling. Open3D's
  duplicate-triangle cleanup compares ordered triples, so it kept such pairs; the mesh cleanup
  and the editor now drop them before the mesh is written.
- **Carrying a texture over**: the same degenerate pair made the new layout collapse (an 8119x17
  image, every piece a sliver, nothing painted, `nan%` reported) and the model came out blank. A
  piece that flattens to no area is no longer scaled up by millions, and a layout that paints
  almost none of its image (under 5%) is refused instead of replacing a good texture with a blank
  one; long, thin objects, whose layouts are long and thin too, are not mistaken for it.

## 0.1.0 — 2026-10-31

The first version.

- **Pipeline**: keyframes chosen by camera motion, subject masks (BiRefNet, IS-Net, U²-Net),
  camera positions with COLMAP 4 and GLOMAP, dense mesh and texture with OpenMVS, cleanup by
  carving with the masks, optional VGGT path. Checks before each stage and quality gates after
  it, with hints; logs and run history per scan. Presets, including one for drone footage of
  large structures.
- **Web interface**: Run tab with Assisted (a guided run that explains each step and suggests
  fixes) and Manual modes; Preview with the 3D model, display modes, hole highlighting, a view
  cube with perspective and orthographic views, and a frame viewer for keyframes and masks;
  orientation tool (click the floor, turn, set the front); Export to STL, GLB, OBJ and PLY at a
  chosen size; duplicate and delete scans; About page with every component's license; Help with
  a worked example.
- **Editor**: sculpt brushes, cut, plane cut, fill and local merge, restore from the raw mesh,
  close holes with lids that follow their rim, remove loose pieces, and texture painting.
  Edits are saved as a custom version next to the pipeline's files.
- **3D printing**: watertight print files rebuilt on a voxel grid, solid or shell, with a
  stand and flat base when needed and a report of what to check.
- **Install**: one Docker image with CUDA builds for NVIDIA GPUs (CPU fallback), installed and
  updated with `./install.sh`; settings remembered per data folder; VGGT as an opt-in layer.
- **License**: Apache-2.0.
