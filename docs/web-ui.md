# The web UI, feature by feature

For how to use it, open **Help** in the app: a walkthrough with screenshots of every screen. This page
is the reference of what each part does and how it is implemented.

```bash
mg ui                       # http://127.0.0.1:8765, workspaces in ./workspaces
mg ui --root ~/scans --port 9000
mg ui --allow-host my-pc.example.ts.net   # also opened as that name (repeatable; or MG_ALLOW_HOSTS)
```

- **Who can reach it** (`Access` in `web/server.py`): the app has no login, so every request's `Host`
  must be this computer (localhost, an IP address, the `--host` name) or an allowed name, which stops DNS
  rebinding, and a POST or PUT must have the app's own `Origin` (the scheme may differ, behind a proxy
  that adds HTTPS) or none, as curl sends. Others get a 403 that says how to allow the name.
  [Use it from your phone](install.md#use-it-from-your-phone) has the setup.

- **Top bar** (`static/topbar.js`, styled by `topbar.css`): the same on every page, written by one
  module that names and links the pages (**Scan**, **Edit**, **Help**, **About**: renaming one is
  one line there) and the GitHub repository. The current scan sits apart on the right, as a chip
  marked "scan" (name only). Help and About have no scan of their own and show the one last
  opened on Scan or Edit (browser storage, `mg.scan`), or none; the Scan and Edit links keep that
  scan. Between the pages and the chip, the page's status line (the run on Scan, unsaved edits on
  Edit).
- **Phone layout** (`static/phone.js`, `phone.css`, `phonescan.js`): the same pages, adapted when the window
  is 700 px wide or less, or is a phone held sideways. That condition is written once per page, as the
  media query of its `phone.css` link, and `phone.js` follows the same one, live: above it no rule and no
  element of the phone's is in use. `phone.js` has what every page shares: the top bar (back, title, ⋮),
  the sheets from the bottom, and `onPhone(fn)`. `phonescan.js` is the Scan page: the list of scans (`/`),
  New scan (`/?screen=new`), a scan (`/#name`) with Progress, 3D and Photos, each an entry of the browser's
  history, so its Back button does what the back arrow does (with a window open, it closes that). The
  views are the page's own: 3D and Photos are the Preview's two, and Progress borrows the Run tab's step
  page, notes, log and buttons, and gives them back when the window gets wide, so a step's options and
  what it asks are the same code in both. The time left comes from this scan's last runs, else from the
  steps' usual ranges, and is left out once a step takes longer. An upload keeps the screen on where the
  browser allows it (over HTTPS). For the list, `/api/workspaces` also
  gives each scan's `last_stage`, `stale` steps, `new_video` (uploaded after the keyframes were made), `upload` (an unfinished one) and
  `video_size` (an uploaded one, stored in the scan).
- **Capture check** (`capture.py`, `static/capture.js`), on a phone in Assisted: is the video good enough, while you
  are still by the object? [How it decides](#the-capture-check) is below.
  - **It starts with the upload's end, on the server.** The request that starts an upload carries the run to start
    after it (`then`: stages, options, and `check`: what was filmed and how), kept in `upload.json`. Answers given
    later go to `POST /answers`, for the steps that have not started yet. The page can be closed all the time.
  - **`check` in `/run`** makes the job ask `capture.judge` after SfM. *Good* carries on; the others end the job as
    `paused`. A check that breaks never stops a run. The verdict is in `.ui/capture.json`, so it survives a restart,
    and lapses when the video changes or an earlier step runs again. `choice: "build"` marks that you went on anyway.
  - Manual, the desktop and the command line send no `then` and no `check`: nothing changes there.
- **3D and Photos by touch** (`static/phoneviews.js`, `static/touch.js`): the Preview's own canvases, on a
  phone. In 3D the fingers go through the same controls as the mouse (`navigation.js`). A row at the
  bottom shows one layer at a time (Edited, Colour, Plain, Raw, Points: the dense cloud, else the sparse
  points); the button beside it opens the look, View options (borrowed) and **Which way is up**, the
  orientation tools. A model opens alone: a button shows the cameras. A layer that is out of date has a
  clock, and the reason in words when it shows. A
  tap on a camera opens its photo: the nearest one drawn within 24 px, unless the model hides it. Photos is
  the frame viewer with the 3D view's strip of thumbnails lent to it (they load as they come into view); the
  photos on each side of the current one are loaded ahead for the swipe. `touch(el, …)` tells one finger, two,
  and a tap apart, for these and for the camera path's map: a finger that moved 8 px, or a second one, is
  never a tap. `touchHint` shows each view's line once per browser (`mg.touch.hints`). The page itself stays
  put: the views say `touch-action: none`, and everywhere else a finger can only scroll (`pan-x pan-y`), so
  a pinch or a double tap never zooms the page. `phone.js` does the same for browsers told to zoom anyway,
  and limits the viewport's scale, which brings back a page that opens zoomed.
- **Pull down to reload** (`phone.js`): the browser's own needs a page that scrolls, and this one is fixed.
  It starts on the top bar or on anything scrolled to its top, never on the 3D view, a photo or a window.
- **On the home screen** (`static/app.webmanifest`, `static/app-*.png`): every page links the manifest, so a
  phone's browser can install the app and open it without its own bars (`display: standalone`). There is no
  service worker: Chrome asks for none, and the app is of no use without the computer. On a phone the page's
  frame is `position: fixed; inset: 0`, not a height in `dvh`, so its bottom bar follows what is visible.
- **The app's icon** (`static/app-icon.svg`): a cube whose two front sides are an M. The PNGs are made from it with
  `rsvg-convert -w SIZE app-icon.svg -o app-icon-SIZE.png`; the maskable one has `rx="0"`, as the phone cuts its
  own shape. `topbar.js` has the cube inline. A changed icon needs new file names: installed apps keep the old one
  for as long as its address is the same.
- **Icons** (`static/icons.js`): the app's icons come from [Tabler Icons](https://tabler.io/icons)
  (MIT), vendored with only the icons used in `static/vendor/tabler-icons/` (its README gives the
  version and how to add one: copy the SVG, add its name to `icons.js`). `icon('eye')` returns
  inline SVG, 1em square in `currentColor`. So far the Export window's eye and the top bar's help
  button (`help-circle`) use it; the GitHub mark, ⋯ and ▾ can move to it later.
- **Scan chooser** (`static/scanchooser.js`, opened by the chip on every page): the scans with a
  thumbnail, the stages done (dots), what they hold, the last run (or "running"), and a larger card
  on hover. Picking one hands it to the page through `mountTopbar(id, hooks)`: Scan selects it,
  Edit switches to it (through the URL's `#scan`, which asks first about unsaved edits), Help and
  About only remember it for their links, since they are read beside a working page. At its foot,
  **New scan…** (name, local video path or upload, as the old left bar's form). Before an upload, here
  and on the Scan page, the page asks the server whether the video fits (`/api/upload-check`: its size
  plus 1 GiB for processing) and shows the numbers if not, with nothing created. Each scan's **⋯**
  menu has **Duplicate…** and **Delete…** on every page, **Remove the video…** for an uploaded one, **Discard
  the upload…** for one that stopped, plus **Upload a video…** / **Replace the video…** / **Continue the
  upload…** on the Scan page (the page adds its own items). A new or copied scan opens on the Scan
  page. Keyboard: arrows, Enter, → / ← for a scan's menu, Esc; a click outside closes it. The full
  scans and workspaces page (#24) will get a "Manage scans…" entry at the foot.
- **Export, on every page** (`static/export.js`, styled by `export.css`): the Export window is one
  module that every page uses. The top bar has **Export…** beside the scan chip (disabled when no
  scan is chosen: Help and About use the scan last opened), and each scan's **⋯** menu has
  **Export…** for that scan. On the Scan page, the assisted run's last step opens the same window. It
  reads the scan's `/state` afresh each time it opens, so it is right on any page.
  - A row whose file is **ready** has an eye button (Tabler's `eye`, from `static/icons.js`; title
    "preview this file", an aria-label naming the file; a button inside the label, so it doesn't tick
    the row) that shows the existing file in the window's 3D preview at once, without making it
    again. `/export/status` names a ready file (and the STL shown for a 3MF) for this; the preview
    names the file it shows. No eye on an outdated file (it no longer matches what Export would make)
    nor on what the preview can't show (OBJ zips, the COLMAP cameras, a cloud over 150 MB).
  - Besides the contents, it shows what the scan has ready (stale results flagged) and its folder on
    disk at its foot, and, under the 3D print row, the print check of the last print exported from
    the version in **From** (marked "outdated: export the print again" once the mesh or orientation
    changed). The Preview tab's Export side panel, which showed these, is gone; so is its "Open in
    editor" button (the top bar's Edit link opens the scan in the editor).
  - A scan with nothing to export yet gets a short window that says so, with **Go to Run** (on the
    Scan page it switches to that scan's Run tab; elsewhere it links to `/?tab=run#scan`).
  - On Edit, with edits not saved yet, the window says at the top that the export is made from the
    saved files only and leaves out what changed since the last save. It never exports the editor's
    unsaved state.
  - A page tells it what it can do through `exportHooks({ unsaved, orient, size, run })`: Edit gives
    `unsaved` (sculpt edits, paint); Scan gives `orient` (fix the orientation in the Preview), `size` (set its real size there; else a link to `/?open=size#scan`) and `run`. Without `orient`, "fix the
    orientation…" links to the Scan page (`/?open=orient#scan`).
  - The 3D preview loads three.js, its loaders, `projection.js` (the Persp / Ortho switch, shared
    with the Scan preview and the editor), `navigation.js` (the mouse and keys, shared too) and the
    view cube only when it first shows a file, so Help
    and About load them only then (each page has the import map).
  - The choices are remembered in this browser as before: contents and formats (`mg.export`) and
    each scan's placement and print settings (`mg.export.<scan>`).
- **Help on every page** (`static/pagehelp.js`, styled by `pagehelp.css`): Scan, Edit and About
  call `pageHelp(page, views)` after `mountTopbar`. It puts a help button (Tabler's `help-circle`,
  title "help on this page (?)", an aria-label) at the right of the top bar, before the GitHub link:
  the top bar is the one place that is the same on every page (About has no `.pagebar`). The Help
  page has no button: it is the help.
  - The button, or `?` (Shift+/; not while the focus is in a text field, nor while another
    window is open), opens a short window about the page and **what it shows now**: `views()` returns
    keys of `VIEWS`. Scan: Run's Assisted or Manual, the Preview's 3D model or Frames & masks, both in
    side by side. Edit: Sculpt mesh or Paint texture. About: itself.
  - Each view is data in `VIEWS` (a label, a few items, and its Help anchor). Each ends with
    **Read more in Help →**, which opens `/help#<anchor>` (in a new tab from Scan and Edit, as the
    top bar's Help link does): `#assisted`, `#run`, `#viewer`, `#frames`, `#sculpt`, `#paint`, and
    `#quickstart` for About. Help has the long text; the window has the short version, so the two
    are kept in step by hand. The test checks that every anchor exists in help.html.
    Help, opened at an anchor, follows that section while its screenshots load above it (they used
    to push it out of view), until you scroll yourself or for 5 s.
  - As in the Export window, Esc closes it wherever the focus is, a click outside closes it, the
    page's shortcuts get no keys while it is open, and the focus goes back to where it was.
  - **Hints** on the pages share one look, `.pghint`: 11 px and muted. A hint that shows every time
    (key reminders, intros) has `data-hint="<id>"` and a small ✕ that hides it in this browser
    (`mg.hints.off`); what it said is in the help window, whose foot then offers "Show the hints you
    closed". `hint(id, html, tag)` writes one in markup a page renders itself. Contextual hints that
    change with the tool or step (the editor's tool line, Cut / Join, the orientation steps) use the
    same look without a ✕. Empty-state messages over a view (`.hint`: "Choose a scan…", "no
    keyframes yet") are unchanged.
- **Scrollbars** (`static/scrollbar.js`, styled by `scrollbar.css`; `topbar.js` imports it, so
  every page has it): the app draws its own scrollbar, thin and in the app's colours, the same in
  every browser, on every scroll area (the Scan page's panels, the editor's side panel, Help's text
  and contents, About's text and license boxes, the scan chooser's list, the windows). The thumb
  brightens when the pointer is over the area and more over the bar; it can be dragged, and a click
  on the track scrolls a page towards the pointer (held: more pages). The browser still does the
  scrolling (wheel, trackpad, touch, keys, scrolling to the focused element).
  - `scrollbar.css`, linked in each page's `<head>`, hides the browser's bars from the first paint
    (`scrollbar-width: none`, `::-webkit-scrollbar`) on everything except text fields and
    `data-scroll="native"`, and turns off the overscroll bounce (`overscroll-behavior: none`).
  - **The document never scrolls.** Scan and Edit are full-window layouts; Help and About are
    `<body class="paged">`: the top bar, then a `.page` box that scrolls (`topbar.css`). The top bar
    never moves, and the page's scrollbar starts under it. `.page` takes the focus on load, so Page
    Down and Space scroll it at once.
  - Scroll areas are found by themselves: any element whose CSS overflow is `auto` or `scroll`, at
    load or added later, gets a bar, so a new panel needs nothing more.
  - Each bar is a `position: fixed` element inside its area (`.mgsb`), placed over its right and
    bottom edges and clipped to what of the area shows. Inside: whatever covers the area covers the
    bar, and a click on it is a click inside the area. Fixed: it takes no place in the layout (grids,
    flex rows, gaps, sticky elements are untouched).
  - It is measured again on content changes (MutationObserver, text included), size changes
    (ResizeObserver on the area and its children), images loading, window resizes, scrolling of an
    outer area, when the pointer reaches the bar, and at every step of a drag, so the end of the
    track is always the end of the content. It is hidden from screen readers; the area itself stays
    scrollable by keyboard.
- **Tabs and modes** (`static/modes.js`, styled by `modes.css`, linked in the page's `<head>`): one
  control for every switch between views, so all pages look and behave the same. On Scan: **Run** /
  **Preview**, **Assisted** / **Manual**, **3D model** / **Frames & masks**, the log's **Live** /
  **History**; on Edit: **Sculpt mesh** / **Paint texture** and the view's **3D** / **3D + texture**
  / **Texture**. (Options of one view, such as the frame viewer's Photo / Overlay / … or the density's
  Relative / Absolute, stay small `.seg` button rows: they change a setting, not what is shown.)
  - One control, two looks. `.tabs`, a page's own tabs (Run / Preview on Scan, Sculpt mesh / Paint
    texture on Edit): words, the chosen one underlined in the accent colour, always in a `.pagebar`,
    the bar across the page's work area under the top bar, the same place on every page. It never
    scrolls away (the editor's side panel scrolls, so the tabs are not in it), and a page can add its
    own items after the tabs (Scan: the orientation note, side by side). The default, a mode inside a page: a segmented control, the
    chosen option raised and underlined. `.wide` shares the row. Both behave the same.
  - The page writes buttons with `data-value` in a `.modes` element and calls
    `modeControl(el, { onSelect })`, which returns `select(v)`, `all(on)` (side by side: both tabs
    shown selected) and `disable(v, off)`.
  - A WAI-ARIA tab list (`role="tablist"`, `role="tab"`, `aria-selected`, Run / Preview with
    `role="tabpanel"` panes), with a roving tabindex: one Tab stop per control, ← → (↑ ↓) to the next
    usable option, Home / End, selection follows the focus. Those keys stop at the control, so the
    page's own shortcuts on them (← → / Home / End step through the keyframes) don't fire as well;
    but only when the option got the focus from the keyboard (Tab). After a mouse click on a tab
    the keys stay the page's. (Not `:focus-visible`: Chromium turns it on at the first key press.)
  - The choice is remembered where it was: the tab (`mg.gtab`), the Preview's view (`mg.pv`) and
    side by side in browser storage, Assisted / Manual per scan (`mg.mode.<scan>`); the editor's mode
    in the URL (`?mode=paint`, kept on reload and when switching scans). Switching the editor's mode
    keeps both modes' unsaved edits; switches wait for each other, as a mode loads its mesh the first
    time.
- **About** (`/about`): the third-party software, AI models and Python packages the app uses, each
  with its license text (`credits.py`: Python packages are read from the installed distributions,
  the rest is listed there with texts in `licenses/`), what those licenses ask (VGGT-1B weights are
  CC BY-NC 4.0, OpenMVS is AGPL-3.0 and runs unmodified in its own container, NVIDIA's CUDA
  libraries come with PyTorch), and a THIRD_PARTY_NOTICES download; `mg notices -o FILE` writes the
  same file for redistribution.
- **Help** (`/help`): the full how-to with screenshots: filming, every screen and stage, every
  option (read live from `options.py`), presets, outputs, printing, editing and troubleshooting.
- **Scan** (`/`) has two tabs (the tabs and modes control; side by side on wide screens): **Run** and **Preview** (the 3D model, the keyframes and masks, the files). A dot on a tab means
  something new there; nothing switches tabs on its own.
- **Run tab**: one layout for both modes. On the left the steps, which are the pipeline (status,
  time, progress bar, a mark when there are warnings or advice); on the right the selected step's
  page (what it does, the run in progress with its sub-steps, the result, warnings and advice, its
  options); the log in a drawer at the bottom (opens by itself on a failure). Options are kept per
  scan (browser storage) and shared by both modes; a value set by the assistant, a preset or advice
  says why. Manual adds tick boxes on the steps, **Run selected** / **Check**, every option on each
  page and an **All steps** overview with each stage's result.
- **Assisted** (Run tab): a guided run. It asks what was filmed and how, picks starting options with
  the reason for each, then goes one stage at a time explaining every option; after each stage
  `advice.py` reads the results (keyframes, mask coverage, registered cameras, how much clean carved
  and how sure the masks were, ...) and offers fixes with "apply & re-run". Every warning,
  suggestion and result on the Scan page is one component (`notes.js`, `notes.css`): an icon, a short
  title (≤ 5 words), one line (≤ 12), buttons (1-3 words) and one closed
  **Details** with the full text. Diagnostics carry their short form (`diagnostics.SHORT`, plus a
  `line` with the case's numbers; `/api/options` serves the table for older stored ones), advice
  items `short`, `line`, `action`, `changes` and the `codes` they explain (folded into their
  Details, not shown again); `tests/test_short_forms.py` checks every code and rule. A fix button
  opens an in-page confirmation (changes from → to, steps re-run, time) before it sets the options
  and re-runs. Manual's stage cards, step pages, the failure banner and Check use the same notes.
  SfM's camera-path warning (`camera-path-jump`, `cameras-far-away`, `cameras-collapsed`) is a note
  with **Continue** / **Stop** (Continue confirms first; Stop runs nothing, remembered per scan) and
  **View path** (also on Manual's step page and stage card). View path opens `camerapath.js`'s view
  in the page, like the Export window (✕, Escape or a click outside closes it; the page gets no keys
  meanwhile and its focus back after): the cameras from above (the scene's `/scene` cameras, as the
  3D view) and the keyframes as a strip, from the manifest's `camera_path`. Hovering a camera shows
  its keyframe, thumbnail (`/thumb/frames/`) and status; hovering a break marks both its keyframes
  on the map and the strip; ← → step through the keyframes; wheel zooms, drag pans, Reset view;
  clicking a camera opens its keyframe in the Frames viewer. Assisted runs send these codes as `pause_on`
  (`GET /api/assist` lists them), so a run that includes later steps stops after SfM (job status
  `paused`, the rest `skipped`) and Continue runs what was held back. While a step runs it
  shows the sub-steps, the latest result, the log on request and Stop (switching to Manual, the
  Preview or another scan never stops a run). The last step, **Place your model**, checks the
  orientation. It remembers where it was per scan (browser storage).
- **Models in the browser**: the preview's and the editor's models and point clouds have one URL each and
  an `ETag`: the browser keeps them and asks each time whether they changed, so an unchanged one is not
  sent again (it matters on a phone: they are tens of MB) and a changed one always is.
- **Scans** (a scan is one video and everything made from it; on disk a folder under
  `workspaces/`): listed in the scan chooser with a thumbnail (a snapshot of the 3D view taken when
  a run produces a mesh, a keyframe until then), keyframes, faces and last activity.
  - **Your own thumbnail:** **Choose the thumbnail…** in a scan's ⋯ menu puts a 4:3 frame over the live 3D view
    (`thumbOpen` in `index.html`); what is inside it is drawn again at a fixed size, without cameras or grid, and
    saved as `.ui/thumbnail.jpg` (`POST …/preview?own=1`). It is shown instead of the automatic `.ui/preview.jpg`,
    which goes on following the results, until **Automatic** removes it (`POST …/preview/automatic`).
- **Uploads** (`static/upload.js`, `web/uploads.py`): every place that takes a video sends it in pieces, and goes
  on from the last byte the computer has. The requests follow the ideas of the IETF's draft for resumable uploads
  (offsets, 409 with the right one, the newest request wins) in plain JSON and `PUT`; `uploads.py` lists them.
  - **On disk:** `<scan>/.ui/upload.part` is what has arrived, its length is the offset, and `upload.json` says what
    is being sent. At the end the file is flushed, renamed to the video's name, and only then does the scan point
    to it and the video it replaces go. A crash at any point leaves one or the other. A new scan is created in the
    same request as its upload, so one that is refused leaves no scan.
  - **Never mixed:** each page makes a random key. Continuing takes the upload over with a new key, and a request
    still writing for the old one is stopped first; from then on that page is refused. A piece at any offset but
    the next is refused and changes nothing. To continue, the file must have the same name, size and sample (12
    bits of 16 kB spread over all of it), and the bits that have arrived must be what is stored.
  - **The page** retries after 1, 2, 4 … 30 s, and at once when the phone is online again or the page visible; a
    request that sends nothing for 30 s, or a question without an answer for 15 s, is given up and tried again. After 15 minutes of that it stops, with **Try
    again**. What the server refuses (no room, another page went on with it) stops it at once, with the reason.
  - **Pieces are 64 MB:** the computer keeps what arrives of a piece that is cut, so big ones lose nothing, and each
    costs a round trip or two.
  - **Room:** what is still to come, plus what other uploads are still bringing, plus 1 GiB must be free, at the start
    and at each piece (507).
  - **Abandoned:** at the start and every hour, `Uploads.sweep` removes uploads that got nothing for 7 days, and
    `.part` files of earlier versions as old. Only those files: the scan stays, with `upload_removed` in its
    `meta.json`, which the pages show.
- **Original or Fast** (`static/prepare.js`): every place that uploads a video has the choice. **Original** is always the one
  selected at first, and Fast is not remembered. The detail that Fast leaves out is only in the original: to have it, send the
  original.
  - **Original** is the file as it is, without its sound: `static/soundless.js` finds the sound's bytes in an MP4 or MOV and
    sends zeros in their place. The size and every other byte stay, so the pictures are the same and nothing is stored on the
    device. A file that is unusual in any way (fragments, unknown boxes, data that overlaps, another format) goes as it is, and the
    page then doesn't say that the sound was left out. The file's other data stays, such as the date, the phone's model and the place
    if the camera wrote it.
  - **Fast** (`static/smaller.js`) is at most 1280 px on the long side and 30 pictures a second, H.264 at about 5 Mbit/s,
    without sound. The browser's own decoder and encoder make it (WebCodecs, through Mediabunny, loaded only then). The pictures keep
    their times, and the phone's rotation is drawn into them. The scan begins with the upload, so closing the page before that
    leaves nothing on the computer.
  - **When it can't be made**, the original goes and the page says why: the browser can't read the video, the encoder fails or
    stops for 30 s on a visible page, no space, an HDR video (its colours can't be checked), or a video that is as small already. If the page
    was hidden meanwhile it starts again, up to 3 times. Fast can't be chosen where the browser has no WebCodecs or H.264
    encoder, or the address isn't https (or this computer's own).
  - **The smaller file is kept on the device** (the browser's private storage) until its upload is done, cancelled or
    discarded, or 7 days. Choosing the same video again goes on from the last byte with it. If it is gone, it is made again,
    and as its bytes are others, the upload starts over (`instead` and `restart`).
  - **What the scan says:** the upload's `prepared` (`version`, and the original's name, size and id) is checked strictly. At the end
    `video_version: "fast"` goes into `meta.json`, or into the added video's entry, and the pages show **Fast version** by the video's name.
- **A deleted scan stays deleted:** requests may still be reading it. The server opens a scan with
  `Workspace(root, create=False)` and makes folders in it with `Workspace.folder`, which never makes the scan itself.
- **Remove the video** (`App.remove_video`): only an uploaded one (a file in the scan's `.ui/`), once keyframes were made
  from it, and never during a run or with an unfinished upload. `/size` says what it frees: nothing when another scan
  has a hard link to it. Older duplicates that point to it get a link of their own first. `video_removed` in
  `meta.json` lets the first step say why it has no video.
- **Several videos** (`web/videos.py`): the first is `video` in `meta.json` as always; the others are its `added`:
  `{number, name, file, state}`. A scan with one video has no such key and nothing about it changed.
  - **Adding one** is an upload with `"add": true`, which needs the cameras of the first one. The run after it, or `/run` with
    `"join": true`, does keyframes, masks and cameras in `.ui/joining`, a workspace of its own with hard links to the scan's
    pictures and masks. Only if [the videos join](pipeline.md#several-videos) do the results take the place of the scan's, by
    renames written down first (`swap.json`), so an app killed half way finishes on its next start.
  - **If they don't join, or the run fails or is stopped,** that folder goes and the scan is as it was. The job ends as `paused` with
    the code `video-apart`; the video's `state` is `apart` (or still `new`), and the pages ask. Only one video can wait: the next
    upload takes its place.
  - **Take out** (`/video/take-out`) removes an added video, its pictures and masks; the cameras are then out of date.
    The first one can only be replaced, which starts over without the added ones.
  - **Remove the video** removes the stored files of all of them, and keeps every picture. Making the keyframes again reads the videos
    that are there and keeps the pictures of the others.
- **Manual** (Run tab) and the scan chooser: create a scan from a local video path or an upload, tick the stages to run,
  pick a preset, set basic or advanced options (generated from `options.py`), **Check** (pre-flight
  only), run and cancel (stages run as `mg` subprocesses). Shows the disk the depth maps will need.
  When a scan has both an MVS and a VGGT mesh, **Clean from** picks which one is carved.
- **Duplicate** (a scan's ⋯ menu): a new scan with the same keyframes and masks (optionally the SfM/MVS
  results too; copy-on-write on btrfs/XFS) to try other settings or VGGT without touching the
  original. An uploaded video becomes the copy's own (a hard link, or a copy where the disk has none), so
  it stays when the original is deleted or gets another video; a video given by path is only referred
  to. Duplicates made by earlier versions point into the original's folder: they get their own video
  just before the original's goes. VGGT writes its own cameras, so running it where SfM cameras exist fails pre-flight
  with a pointer to this (or `force`).
- **All steps** (Manual): one card per stage with live progress and the sub-step it refers to (e.g.
  `DensifyPointCloud: Estimated depth-maps 12`), timings and the key numbers from the manifest
  (registered frames, reprojection error, faces, which raw mesh was cleaned, ...). Outputs older
  than their inputs are flagged **stale**. Their layers stay in the Preview, dimmed and marked
  with a clock icon whose tooltip says which earlier step changed and where to re-run from
  ("made before the masks changed: re-run from SfM"); the Preview opens on the most advanced
  result, outdated or not. New masks make clean and texture stale, and SfM and MVS too when SfM ran with
  `mask_sfm`. **re-run from here** ticks that stage and the ones depending on it, staying on
  one path (MVS or VGGT) so the two are never mixed.
- **Failures**: a banner with the failing stage, the error, its hint and a link to the log;
  warnings and errors are listed on each stage card.
- **Log** (drawer): live stage output (COLMAP internals hidden by default), and a History tab with every
  stage run and the OpenMVS tool logs, each viewable or downloadable.
- **Export…** (top bar, a scan's ⋯ menu; see above): tick the contents and pick each one's
  format: textured model (GLB, OBJ + MTL + PNG), clean mesh with vertex colours (GLB, PLY, OBJ), 3D print (STL or 3MF; height, solid / shell /
  auto, which way the shell grows and how thick, minimum wall, stand, flat base), raw mesh (PLY,
  OBJ, GLB), dense point cloud (PLY) and cameras (the COLMAP model). From the pipeline or the
  custom version (raw mesh, cloud and cameras only from the pipeline), with orientation and a
  the scan's real size, or a typed height, shared by everything (GLB in metres, the others in millimetres; the cameras
  stay in the reconstruction's frame). One content is one file, several are one zip with a folder
  each. Shows each built file in 3D and, for prints, the report. Choices are remembered.
- **Edit** (`/edit`): sculpt the clean mesh (draw, dig, inflate, deflate, smooth,
  flatten, pinch, grab, decimate (edge collapses inside the stroke down to the Density ÷k,
  applied on release, open edges and the stroke's border locked, no folds), cut away, with an option
  to cap what a cut opens; **Adaptive detail** (tick box) splits edges around each dab first, up to the
  Density ×k (1.5–8, default 2: k times the vertices the mesh has at that place when the stroke
  starts, each vertex's mean edge then; vertices added during the stroke inherit it, so one stroke
  counts once and a new one applies the factor again; or, with the **Absolute** switch, a target
  for both brushes as a share of the scan's typical density (13–800%; from the scan's typical edge, `scan_edge` from the server), which strokes
  converge on; at most 50,000 new vertices per stroke), by longest-edge bisection with the neighbours split too (no cracks), so
  the brushes always have vertices to shape; fill + merge to add
  volume, e.g. close the hole of a ring shape: by default only the region around the fill spheres
  is rebuilt (`meshops.local_merge`: the union surface at the mesh's own edge length, cut along the
  region's border and stitched to the untouched mesh; openings the spheres partly cover are taken
  in whole), or the whole mesh at a chosen voxel size; a plane cut
  that closes flat; close all holes; remove loose pieces; **restore**: brush over the raw mesh,
  shown as an amber ghost, to bring back what clean carved away; clean only deletes raw vertices,
  so restored triangles weld in seamlessly) and paint the texture on the model or on the flat atlas (brush,
  restore original, blur, smudge, clone, lighten, darken, saturate, desaturate, colour picker; clone
  on the model copies by place on the surface; **Rebuild layout** re-cuts the texture by the model's
  sides with an angle and a minimum piece size, or **Edit seams…** with the seams drawn on the
  model, cut along mesh edges and joined with a brush; see `atlas.py`; after a sculpt, **Texture
  my edits** runs the texture stage on the edited mesh and **Carry the texture over** transfers the
  old texture to it by nearest point, `atlas.transfer`; before either, and in Paint, the saved mesh
  is checked for what breaks or spoils texturing - pillows, bow-tie vertices, non-manifold edges,
  degenerate faces, pieces that flatten to no area, flipped faces - with how much of the mesh and
  the fix; **Sanitize mesh…** in Sculpt checks the mesh being edited and runs the fixes ticked, each
  with a time estimate for this machine and face count, as one undo step: see `meshfix.py`),
  with undo. Edits are saved as a **custom version** in `mesh/custom/` and never change the
  pipeline's files: a sculpt writes `custom/mesh_clean.ply` (its exports are made when asked); the
  texture stage then projects the photos onto the custom mesh (when it is newer than the clean
  mesh) into `custom/textured.ply`, which you can paint; painting the pipeline's textured model copies
  it into `custom/` first. Export offers both versions, the viewer has a **Custom
  (edited)** layer, and **Delete custom version** goes back to the pipeline's.
- **Keyframes**: thumbnail strip with optional mask overlay; click one to view from its camera,
  double-click to open it in the frame viewer. A player in its header (first, previous, play /
  pause, next, last, and the position, e.g. `12 / 60`) and, on the 3D model, ← → Home End step
  through the frames: each step is a click on that thumbnail (selected, scrolled into the strip, the
  view flies to its camera and highlights it). A press anywhere in the strip (thumbnail, scrollbar,
  header) focuses it, so the keys reach the player; a checkbox or button with the focus lets them
  through, a text field or slider keeps them. Each thumbnail's tooltip gives its file name and what
  a click and a double-click do (no hint line). A keyframe SfM didn't place is still selected, with
  "no camera for this frame", and the view stays. Play steps at 2 frames a second and stops on the
  last one (play again starts from the first); moving the view, a player key or button, leaving
  the 3D model or the scan, orienting or hiding the page pauses it.
- **Frames & masks** (Preview tab): every keyframe full size (`/image/<frames|masks>/<file>`) as
  photo, mask overlay, a compare slider, side by side or mask alone, zoom and pan, arrow keys. Each
  says how sharp it is against its neighbours, the mask's share of it and whether SfM placed it
  (`/frame-stats`, cached); **Flagged** steps through the ones worth a look (blurrier than the
  neighbours, no camera, an empty mask or one that jumps in size).
- **Orientation** (Preview → the **Orientation & origin** icon button in the Layers box, or the assisted run's last step): click the spot that rests
  on the floor, turn in 90° steps, "this view is the front", free rotate / move handles, centre,
  drop to floor. Saved as `orientation.json` (the SfM → Y-up transform plus the SfM model it was set
  against: re-running SfM makes it lapse). `workspace_alignment(up="auto")` returns it, so every
  export uses it; exports made with an older one are outdated and made again when asked. Meshes
  stay in the SfM frame; nothing re-runs.
- **Real size** (Preview → the size line in the Layers box; on a phone, beside **Which way is up**): two points clicked on the model
  and the length between them. `POST /scale` saves `scale.json` (`scale.py`: the points in the SfM frame, the length, `mm_per_unit` and
  the SfM model it was set against, so re-running SfM makes it lapse, like the orientation). The line shows the
  width × height × depth, as placed, of the top edited, textured or clean model shown; the panel measures between any two points. The
  meshes stay in the SfM frame.
  - Exports use it unless a height is typed: GLB in metres, the others in millimetres; the COLMAP cameras stay in the
    reconstruction's frame. A 3D print is then true to size: nothing is stretched to a height, so the flattened base is missing from it
    and a stand adds to it. `print_height`, the scan's own option, only counts while no real size is set.
  - `mm_per_unit` is in an export's settings only when used, so files made without a real size stay ready.
  - A mesh made before the current cameras is in the earlier frame, at another scale (`made_before_cameras`): it can't be used to set the
    size, and its exports are not scaled and say so.
  - One panel at a time with the orientation tools; an orientation not saved yet keeps its panel open.
- **Find shapes** (Preview → under the size line, or `/?open=shapes#scan`; on a phone, beside **Real size**): the flat faces, cylinders and spheres of a man-made
  object with their measurements (`shapes.js`; how they are found: [pipeline.md](pipeline.md#find-shapes)). `POST /shapes` starts `mg shapes` as a process of its own
  (`ShapeSearch`), beside the pipeline's runs: it only reads the mesh, so it is no stage and is not in Progress; it can be stopped, goes on when the panel or the page is
  closed, and is refused while a run is using the scan. The panel polls `/shapes/job`.
  - The colours are the same triangles drawn over the scan (`GET /shapes/surface`: the mesh with a label per face), so the layers stay as they were. A click on the model selects.
  - Matched, absorbed and left over add up to the whole surface. Leftovers under 0.15% of it are counted together.
  - A leftover's photos are the keyframes that see it with nothing in the way, best first and from different sides, with its outline. They need the cameras the mesh was made with.
  - The result is outdated when the mesh it was made from changes, or when another becomes the one to look at (edits saved or deleted). It is then still listed, not drawn.
  - Lengths are kept in the reconstruction's units and turned into mm when shown, so the real size changes the numbers alone.
  - The **Model** tab builds a closed solid from them ([how](pipeline.md#a-model-made-of-the-shapes)). `POST /shapes/build` (`{"tidy": true, "parts": {"p1": "in"|"out"}}`) runs `mg shapes --build` the same way as a search.
    The choices are the last model's while it is current, else the proposal. `GET /shapes/solid` is the model with a part per face, drawn instead of the scan; `GET /shapes/deviation` is the scan's mesh with a distance per face.
  - The model is outdated when the mesh changes or another search gives other shapes: still listed, not drawn, not exported. The leftovers stay in the **Shapes** tab whether or not there is a model.
  - **Details** the user adds (`shapedetail.js`; [how](pipeline.md#details-the-user-adds)): from a listed area, or with a brush on the scan. While marking, the left button and one finger mark on the model and turn beside it; two fingers, the wheel and the other buttons
    move the view as always, and a second finger takes back the stroke it interrupts. After each stroke `POST /shapes/detail/try` answers with every kind's match or the reason it is none, and the part, drawn as just what it adds to the model or takes away.
    `POST /shapes/detail` keeps it, `/shapes/detail/remove` takes it out, and `/shapes/details` works all of them out with the parts ticked now. The server keeps the last scan in memory for this, so an answer takes a fraction of a second.
    `by_hand` in the same calls gives a detail by its typed sizes alone; the answer says which `side` the scan shows, or none, and then the page asks.
  - **Real sizes** of the parts found (`shapeedit.js`; [how](pipeline.md#real-sizes-for-the-parts-the-app-found)): `POST /shapes/part/try` answers with the part, what goes along with it, which end stays and what would come loose; `/shapes/part` keeps it; `/shapes/detail/remove` with
    the id of the sizes (`e1`) puts the part back as measured. `/shapes/details` also gives the parts with their typed sizes and those whose part was not found again.
  - The panel's main button sticks to its bottom edge. On a phone, adding a detail is two pages, where and what.
- **3D preview** (three.js): camera frusta, sparse points, dense cloud, raw / clean / textured
  mesh, all in one Y-up frame. The **Layers** box (top left, one fixed width whatever is open or
  ticked: long lines wrap inside it) holds, under the layer rows, a
  **View options** line that folds and opens (kept per browser, `mg.viewopts`), then the display
  row. View options: **Point size**, shown only while the sparse points or the dense cloud are on
  screen, and **Highlight holes**, which draws the open edges in orange and counts the openings
  (also in the editor); folded, the line shows a blue "holes" while it is on. The display row: four
  small spheres, each drawn once in its mode with the viewer's own materials and lights, the shown
  one ringed: colours, solid grey, wireframe, or solid + wires (fading out where triangles are under
  a few pixels); `W` cycles them (kept in `mg.display`). At its right, the **Orientation & origin**
  icon button (Tabler `rotate-3d`) opens the orientation tools.
- **View settings** (`static/viewsettings.js` + `viewsettings.css`, the same in the Scan preview
  and the editor): View options (a folding line holding the page's viewer settings; a checkbox
  marked `data-note` shows its note on the folded line while ticked) and the display spheres, drawn
  once per page by a throwaway renderer. The box keeps one fixed width (`.vs-box`). In the editor
  it floats top left over the 3D view (hidden in the Texture-only layout): in Sculpt, Highlight
  holes and the spheres (`W`); in Paint, **Show texture unlit** and no spheres, since painting
  always shows the texture. The editor keeps its own keys, `mg.editDisplay` and `mg.editViewopts`,
  so it can sculpt in grey while the preview stays in colour.
- **View cube** (`static/viewcube.js`, in the Scan preview, the Export preview and the editor):
  the camera's direction with Z-up labels as in the print files; click a face, edge or corner to
  look from there; a button frames the model, another (or key `5`) switches perspective /
  orthographic. Point clouds travel as packed binary (f32 xyz + u8 rgb, sampled
  server-side to ≤600k), meshes as cached GLB, all frusta are a single draw call, and the view
  renders only on interaction (draw-call / triangle counter bottom-right).
- **Navigation** (`static/navigation.js`, the same in the Scan preview, the editor and the Export
  preview): left- or right-drag turns about the target, middle-drag pans, the wheel zooms, and
  `Space` held + left-drag pans (not while typing in a field; over a 3D view Space neither scrolls
  the page nor presses the focused button). The near and far clipping planes follow the camera's
  distance to the target, scaled by what was framed, so nothing is cut when you come close (#22).
  In the editor a left-drag on the model is the tool, and the flat texture view keeps its own pan
  (right-, middle- or Space-drag) and wheel zoom. Where each view starts and what its frame button
  does stay its own: the Preview's 3/4 view (from the front while placing the model), the
  editor's front view.

Needs no extra Python packages; three.js, three-mesh-bvh and Mediabunny are bundled in `static/vendor/`, so it works offline.

## The capture check

`capture.py` looks at what the first three steps already measured, plus one thing of its own: **where the object is and
from which sides it was in the picture**. The object is the part of the sparse cloud that falls inside the masks of the most
pictures. A mask alone can't say it: with the object out of the picture, it outlines something else. This takes 1 to 3 s.

A wrong *film it again* costs you time, a wrong *good* only processing. So what is unclear is good.

| Verdict | Rule | What it rests on |
|---|---|---|
| Film it again | under half of the pictures placed | the same limit as SfM's own gate; sped-up videos placed 0 to 13% |
| Film it again | fewer than 20 keyframes | a judgement |
| Film it again | the cameras cover under 15°, or sit on top of each other (not for an object that turned; the 15° not for a drone) | videos cut to a moment cover 8 to 9° |
| A side is missing (the phone offers to film just that side) | 75° or more without a picture of the object, only for *All the way around* or no answer | complete orbits leave 5 to 20°, one 59°; cut ones 97° or more |
| The pictures don't connect | a jump in the camera path with at least 10% of the pictures on each side, and the path doesn't go on from where it was | a sped-up video had it; a few stray pictures are ignored (one real capture, one made) |
| The object is often out of the picture | more than 25% of the pictures | a judgement: one real capture has 19% and passes |

*Only one side* and *The object turned* are never held against you. With no answer, a capture of one side waits and says
"If you meant to film only a part, build it". An object that turned in front of a still camera looks like a capture that failed,
so the page offers **The object turned, not me**, which places the cameras again by the object alone.

**What it was tried on.** Four captures of our own, twelve public object orbits and public drone clips, and copies of some of
them made worse on purpose, all judged as *All the way around*:

| Capture | Placed | Widest gap | Verdict |
|---|---|---|---|
| 12 public object orbits | all | 5 to 20°, one 59° | good, all 12 |
| Own: two complete orbits | all | 12° | good |
| Own: the object out of 19% of the pictures | all | 47° | good |
| Own: a person, front and sides | all | 105° | a side is missing |
| First half of the video, 3 captures | all | 195 to 247° | only one side |
| 30% of the way cut out, 2 captures | all | 97°, 160° | a side is missing |
| A moment of it, 2 captures | all | 351° | film it again |
| 5 times as fast | 56 of 84 | 65° | the pictures don't connect |
| 12 times as fast, 3 captures | 0 of 35, 3 of 24, 0 of 12 | | film it again |
| Blurred all along, 2 captures | all | 8 to 9° | **good** |
| Dark and noisy | all | 20° | **good** |
| The object turned (made), not said | none | | film it again, with the question |
| The same, said | all | 8° | good |
| 3 public drone clips, arcs of 34 to 174° | all | 186 to 326° | only one side; good if said so |

What this can't support:

- **There are few captures, and most bad ones are made from good ones.** The limits separate these; they are not
  tuned on many people's videos.
- **Blur, darkness, shiny or plain objects are not told.** Evenly blurred or dark videos had every camera placed, with 7 to 12% of
  the 3D points. That may be a poor model, but the number of points also varies four times between good captures.
- **75° is a choice, not a cliff.** Two public orbits were rebuilt with pictures left out (a third of the pictures, low
  resolution). The part of the object within 1% of the full result: 93 to 98% with gaps of 54 to 69°, 90 to 93% with 79 to
  85°, 92 to 94% with 102 to 132°. Filming from above softens it.
- **Object cut off at the edge** of the picture is not told: only its middle is checked. Missing altogether is: in the
  capture where it was compared with the pictures by eye, it matched.
- **Turntables:** only a made one was tried.
- **A faster check** with fewer keyframes was not measured, so it is not offered. On 16 processor cores without a graphics
  card the check takes about 4 minutes for 150 keyframes.
