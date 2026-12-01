# Folio — a lightweight PDF reader & editor for Windows

Read, edit and prepare PDFs without Acrobat. Free and open source (AGPL-3.0).

## Download

Get **`Folio-Setup-<version>.exe`** from the [latest release](https://github.com/SlamHammerfist/Folio/releases/latest)
and run it. It installs for your user without admin rights (or for all users if you choose), adds a
Start Menu entry, an optional desktop shortcut, PDF "Open with" registration, and an uninstaller under
*Settings → Apps*.

To make Folio your default PDF app: right-click any PDF → *Open with* → *Choose another app* →
pick **Folio** → tick *Always*.

> **Windows may warn about the installer.** It isn't code-signed, so SmartScreen can show "Windows
> protected your PC" (choose *More info → Run anyway*), and PCs with **Smart App Control** turned on may
> block it outright. Once Folio is installed, updates don't need a new installer (see below), so this
> only affects the first install.

## Updates

Folio checks GitHub for a new release every time it starts and every 6 hours while it's open (turn it
off under *☰ → Help → Check for Updates Automatically*, or check any time with *☰ → Help → Check for Updates*).
The check reads the latest release's small `update.json` download, which isn't subject to GitHub's
limit on anonymous API requests; the API is used only to fetch release notes when there is an update. When one is available it shows the
release notes and offers **Download and Install**, **Remind Me Later** or **Skip This Version**.

Normal updates are small (a few hundred KB): Folio downloads a patch with only its own code, verifies
its SHA-256 against the published value, then closes and lets its update helper swap in the new code
and restart Folio. Large files that didn't change (the OCR language data) are taken from the current
installation after checking their SHA-256; if they don't match, Folio uses the full update package. The helper runs on Folio's own signed Python, so no new program has to be started, and Windows
asks for administrator approval only when Folio is installed in Program Files. Releases that change the
bundled runtime (Python, Qt or PyMuPDF) fall back to the full, checksum-verified installer.

## Features

**Tabs**
- Open several PDFs at once, each in its own tab with its own zoom, undo history and unsaved state
- Ctrl+W closes a tab, Ctrl+Shift+W closes all, Ctrl+Tab / Ctrl+Shift+Tab switch, middle-click closes,
  drag tabs to reorder; right-click a tab for Close Other Tabs / Close All Tabs
- Closing the window with several tabs open asks whether to close all tabs or just the current one
  (tick "Don't ask again" to always close all)
- Double-clicking PDFs in Explorer opens them as tabs in the running Folio window

**Look**
- A clean, modern window: one slim top bar, a **floating tool palette** beside the page, a floating
  page / zoom pill at the bottom, an icon sidebar (Pages, Bookmarks, Search, Comments) and soft page shadows
- All menus live behind the ☰ button at the top left (or Alt+F / F10); every keyboard shortcut works as before

**Read**
- Page layouts: Single Page, Continuous, Two Pages, Two Pages with the cover separate; zoom
  (Ctrl + wheel, Fit width / Fit page); page thumbnails; **full screen** with F11
- **Bookmarks** panel: the document's table of contents as a tree; click to jump; add, rename, delete
  and drag to reorder (saved in the PDF, undoable)
- Reopens each PDF at the page and zoom you left it, and reopens your last tabs on start-up
  (*☰ → View → Reopen Tabs from Last Time*)
- **Crash safety**: recovery copies of unsaved work (offered back after an unexpected exit), and an
  error log (*☰ → Help → Open Log Folder*)
- Find text (Ctrl+F) with Next / Previous buttons and a match counter; F3 / Shift+F3 or Enter / Shift+Enter
  step through matches; **Match case** and **Whole words** options; a **Search** sidebar tab lists every
  match with its surrounding text; phrases are found across line breaks
- Select and copy text, clickable links, password-protected PDFs, printing
- **Dark mode**: *☰ → View → Theme* (System / Light / Dark) or the moon/sun button in the top bar, plus
  *☰ → View → Dark Pages* to show pages with inverted colours for night reading (display only)

**Edit** (floating tool palette: related tools share a button; click the active one again, or hold it, to switch)
- **Add Text** – click and type; double-click later to edit, drag to move
- **Edit Text** – click any paragraph to edit it as a whole. Formatting is kept: bold, italic,
  colours, sizes and the PDF's own fonts (re-used when they contain the characters you type, otherwise
  the same font installed in Windows, otherwise a close standard font). Ctrl+B / Ctrl+I / Ctrl+U toggle
  bold / italic / underline. Text re-wraps in its column; line breaks are kept; Enter adds a line,
  Ctrl+Enter or clicking outside finishes, Esc cancels
- Highlight, underline, strikethrough, sticky notes
- Freehand drawing, boxes, ellipses, lines, arrows (colour + width in the floating tool options bar)
- Images and a saved **signature** (draw, type or load an image once, reuse it)
- **Whiteout** and **Redact** (both truly remove the text underneath)
- **Stamps** (Approved, Draft, Confidential, Received with date, ...) and quick **marks** (✓ ✗ ● date)
- **Comments** sidebar tab listing every annotation; click to jump, right-click to recolour or delete
- Select an annotation to move it, Delete to remove it, right-click to recolour
- Unlimited-ish undo/redo (Ctrl+Z / Ctrl+Y)

**Prepare**
- Pages: rotate, delete, insert blank, insert from other PDFs/images, drag thumbnails to reorder
- Extract pages, split a document (every N pages or by ranges), combine files (PDFs + images)
- **Crop** pages (drag a box; apply to this/selected/all/odd/even pages), **Trim White Margins**,
  Remove Crop
- **Copy / Move pages** into another open document
- **Export** pages as PNG/JPEG images, or the document's text as .txt
- Fill forms (click a field), and *prepare* forms by adding text fields and checkboxes
- Page numbers, watermarks, flatten annotations/forms, edit document properties
- Password protection (AES-256), remove a password, reduce file size
- **Recognize Text (OCR)** for scanned PDFs: adds an invisible text layer so scanned pages can be
  searched, selected and copied while looking exactly the same. A bar offers it when a document
  looks scanned. English is included (Tesseract tessdata_best); rotated scans are handled

## Notes / limits

- Edit Text keeps per-word formatting and re-uses the document's fonts where possible. Links inside an
  edited paragraph and underlines drawn as separate lines in the original aren't carried over, and if a
  paragraph grows a lot it can run into content below it.
- Digital (certificate) signatures aren't supported; the Sign tool places a signature image.
- OCR quality depends on the scan; very low-resolution or skewed pages may come out with errors.
  Only English language data is bundled.

## Building from source

Requires Windows, Python 3.15 and (for the installer) Inno Setup 6
(`winget install JRSoftware.InnoSetup`).

```powershell
.\build.ps1             # stage dist\FolioApp + update package
.\build.ps1 -Installer  # ...and dist\Folio-Setup-<version>.exe
```

Run from source with `.\.venv\Scripts\python folio_main.py [file.pdf]`.

**Why no Folio.exe?** Windows Smart App Control blocks unsigned programs it hasn't seen before, and
every freshly built .exe is new. So Folio ships with the official, signed `pythonw.exe` (Python
Software Foundation) and unmodified Qt / PyMuPDF libraries, all of which Windows recognises, and the
shortcuts start Folio through it. `installer\stage.py` assembles that bundle.

## Releasing

1. Bump `APP_VERSION` in `folio/__init__.py` (and `RUNTIME_REV` in `installer/stage.py` if the
   bundled Python/Qt/PyMuPDF changed).
2. Write the notes in `release-notes/<version>.md` and commit.
3. Run `.\release.ps1`. It builds everything, writes checksums, tags `v<version>`, pushes, and publishes a
   GitHub release with the installer, its `.sha256`, the full update package (`update.json`) and the
   slim patch (`update2.json`, which lists the files it keeps from the current installation).

## Tests

```powershell
.\.venv\Scripts\python tests\e2e_test.py <out-dir>          # every tool, end to end
.\.venv\Scripts\python tests\paragraph_test.py <out-dir>    # paragraph editing / reflow
.\.venv\Scripts\python tests\formatting_test.py <out-dir>   # formatting kept when editing text
.\.venv\Scripts\python tests\tabs_test.py <out-dir>         # tabs, close prompts, single instance
.\.venv\Scripts\python tests\updater_test.py <out-dir>      # updater against a local fake GitHub
.\.venv\Scripts\python tests\update_apply_test.py <out-dir> # real in-place update of a staged copy
.\.venv\Scripts\python tests\theme_test.py <out-dir>        # light / dark / system themes, Dark Pages
.\.venv\Scripts\python tests\ocr_test.py <out-dir>          # OCR text layer, rotations, cancel, undo
.\.venv\Scripts\python tests\find_test.py <out-dir>         # find next / previous, F3, counter
.\.venv\Scripts\python tests\patch_test.py <out-dir>        # slim patch updates (needs a fresh build)
.\.venv\Scripts\python tests\basics_test.py <out-dir>       # bookmarks, remembered place/tabs, crash recovery
.\.venv\Scripts\python tests\comfort_test.py <out-dir>      # page layouts, full screen, search options/results
.\.venv\Scripts\python tests\prepare_test.py <out-dir>      # comments, stamps/marks, crop, export, copy/move pages
```

## Project layout

```
folio/app.py            main window, tabs, menus, page/prepare operations, update UI
folio/viewer.py         page view + all interactive tools
folio/richedit.py       formatting-preserving paragraph editing
folio/document.py       document model, save, undo/redo
folio/dialogs.py        signature, split, combine, page numbers, watermark, update ... dialogs
folio/updater.py        release check, download + checksum verification
folio/update_helper.py  applies an update package and restarts Folio
folio/theme.py          light / dark colour sets and palette
folio/ocr.py            OCR: recognise scanned pages, write the invisible text layer
folio/bookmarks.py      Bookmarks panel (PDF outline)
folio/searchpanel.py    Search results panel
folio/comments.py       Comments panel
folio/session.py        error log, unexpected-exit detection, recovery copies
tessdata/               Tesseract English language data (Apache-2.0)
folio/icons.py          icons (Windows Segoe Fluent icon font)
installer/              stage.py (bundle + update package) and folio.iss (Inno Setup)
```

## License

Folio is licensed under the [GNU AGPL v3.0](LICENSE). It bundles PyMuPDF/MuPDF (AGPL-3.0),
Qt for Python (LGPL-3.0), Python (PSF License) and Tesseract language data (Apache-2.0); see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
