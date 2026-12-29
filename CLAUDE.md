# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## How the docs are organised — read this first

This file holds only what every session needs. Everything module-specific — API/NDJSON details, worker internals, measured 한글/Acrobat behaviour, past bugs — lives in **`docs/modules/`**. Before changing a module, **read its doc and the shared docs it links to; skip the rest.** When you learn something hard-won, write it into that module doc (keep the "measured, verified, why" style), not here; only cross-cutting conventions belong in this file.

| Sidebar (v1.4+) | Code | Read |
|---|---|---|
| **삽입그림 정리** (HWP Image Cleaner; older text says 삽입그림 정리기) | `src/pages/HwpImageConverter.tsx` · `api-modules/hwpImage.ts` · `hwp_worker.py` | [hwp-image](docs/modules/hwp-image.md) → as needed [hwp-rotation](docs/modules/hwp-rotation.md) · [hwp-link](docs/modules/hwp-link.md) (링크 걸기) · [hwp-cellfill](docs/modules/hwp-cellfill.md) (셀 배경그림) · [hwp-pages](docs/modules/hwp-pages.md) (page chips) |
| **한글 합본** (HWP Merger; 한글 합본기) | `src/pages/HwpMerger.tsx` · `api-modules/hwpMerge.ts` · `hwp_merge.py` | [hwp-merge](docs/modules/hwp-merge.md) |
| **표지 제작** (Cover Maker) | `src/pages/CoverMaker.tsx` · `api-modules/cover.ts` · `hwp_cover.py` · `resources/cover/` | [cover](docs/modules/cover.md) |
| **PDF 변환** (HWP → PDF) | `src/pages/HwpToPdf.tsx` · `api-modules/hwpPdf.ts` · `hwp_topdf.py` · `ps_stitch.py` | [hwp-pdf](docs/modules/hwp-pdf.md) · [ps-stitch](docs/modules/ps-stitch.md) (torn pictures, gradient seams, transparency, shadows/soft edges) |
| **목차 검토** (TOC consistency check) | `src/pages/TocCheck.tsx` · `api-modules/tocCheck.ts` · `toc_check.py` + `toc_doc/blocks/find/align/both/text/pages/hwp5/hwpx.py` | [toc-check](docs/modules/toc-check.md) (owner's rules: doubts only, three modes; text whitelist; 한글 page scan) |
| **PDF 압축** (PDF Compressor; PDF 압축기) | `src/pages/PdfCompressor.tsx` · `/api/compress` in `server.ts` | [pdf-compress](docs/modules/pdf-compress.md) |
| **이미지 변환** (Image Converter; 이미지 변환기) | `src/pages/ImageConverter.tsx` · `/api/image/*` in `server.ts` · `worker.py` | [image-convert](docs/modules/image-convert.md) · [metafile](docs/modules/metafile.md) |

Shared docs: [theme](docs/modules/theme.md) (light/dark colour rules — read before writing any UI) · [hangul-com](docs/modules/hangul-com.md) (driving 한글 over COM: which version, hidden window, orphans, security dialog — read for anything that launches 한글) · [hwp-format](docs/modules/hwp-format.md) (HWP 5.0 records; picture number ≠ stream number — read before editing any OLE record) · [hwp-pages](docs/modules/hwp-pages.md) · [metafile](docs/modules/metafile.md) (WMF/EMF via GDI+) · [build-workers](docs/modules/build-workers.md) (rebuilding exes, hidden imports) · [auto-update](docs/modules/auto-update.md) · [widget](docs/modules/widget.md) (미니 위젯 dock mode: two windows, click-through, window-sizing pitfalls — read before touching window placement in `electron-main.ts`/`electron-widget.ts`). Index: [docs/modules/README.md](docs/modules/README.md). Human guides (Korean): [docs/유틸리티_추가_가이드.md](docs/유틸리티_추가_가이드.md), [docs/자동업데이트_배포_가이드.md](docs/자동업데이트_배포_가이드.md).

## What this is

KS-Works-Utility (shown to users as **KS-Utility** — window title, `build.productName`: shortcuts, Add/Remove Programs; repo, folders, `name`/userData, exe and installer file names keep the old name) is a **Windows-only desktop app** (Electron) bundling seven office utilities for company staff, with a Korean-language UI:
- **삽입그림 정리** — converts every picture *inside* HWP/HWPX documents (several files or folders at once) to JPG in place (fixes 한글 layout breakage from WMF/EMF/PNG-heavy documents), optional 사이즈 조정, straightens rotated pictures, 추가 기능 링크 걸기 / 셀 배경그림 꺼내기. No 한글 needed (uses it only for exact page numbers when installed).
- **한글 합본** — merges HWP/HWPX documents through 한글's own 끼워 넣기 (COM; needs 한글), keeping each document's layout; 합본 (각 파일 홀수 시작 switch) or 합본 + 간지; optional picture cleaning first. Rewritten from a colleague's `KS-Merge`.
- **표지 제작** — from the owner's `KS-AutoCover`: spine (책등) width from pages · paper · weight · 양면/단면 → `- 표지.hwp` from a per-size template (no 한글) as a clipboard cut; or with an attached 원고, its first page on the front (needs 한글).
- **PDF 변환** — also from KS-AutoCover: prints through the **Adobe PDF** printer with a hidden 한글 of the chosen version (2010 default · 2022 · 2007), TrueType 자동/윤곽선 (윤곽선 default), 문서 전체 or 페이지 선택 (한글's 일부분 — 쪽번호); merges pictures 한글 tore into strips (also shadow/soft-edge pictures sent row by row), removes gradient band seams and turns transparent fills (checkerboards, gradients that hid what is under them) into real transparency (every version). Needs Acrobat.
- **목차 검토** — pre-print check of a book: 목차·표목차·그림목차 against body headings/captions (text, page, missing, order), 간지 lists and running heads; takes the HWP **and** the print PDF, both required (letters from the HWP, pages from the PDF's printed labels and 한글's drawn page). Reports only doubts, as an errata table 위치 · 오류 · 정정 · 사유. Writes nothing.
- **PDF 압축** — re-encodes a PDF with Ghostscript iteratively to hit a target size.
- **이미지 변환** — batch-converts images (incl. WMF/EMF via Windows GDI/GDI+) to JPG.

UI strings, error messages, and log lines are intentionally in Korean — preserve that when editing. Nothing is uploaded anywhere; all processing is local.

## Commands

```powershell
npm install              # install Node deps

npm run dev              # dev: tsx runs server.ts, which mounts Vite in middleware mode on http://localhost:3000
npm run lint             # type-check only (tsc --noEmit); there is no separate test suite
npm run build            # vite build (frontend → dist/) + esbuild bundles server/electron-main/preload → dist/*.cjs
npm start                # run the built server standalone (node dist/server.cjs), no Electron
npm run dev:electron     # build, then launch Electron pointing at dist/electron-main.cjs
npm run build:exe        # build, then electron-builder → NSIS installer in release_build/
npm run release          # build, then electron-builder --publish always (uploads to GitHub Releases; needs GH_TOKEN)
```

Notes:
- The default shell is PowerShell. `npm run clean` deletes `dist/` (plain Node, works in any shell).
- **Runtime npm packages are only `express` and `electron-updater`** — electron-builder packs every `dependencies` entry into the asar (unused PDF/image libraries once made it 132 MB). Everything bundled by Vite/esbuild (React, router, icons, build tools) belongs in `devDependencies`; add to `dependencies` only what `dist/*.cjs` `require()`s at runtime (`--packages=external`).
- There are **no automated tests**; `lint` (tsc) is the only static check. Python workers are tested by hand against real documents in `D:\작업방\`.
- A dev Electron run (`!app.isPackaged`) keeps its settings in `%APPDATA%\ks-works-utility-dev\`, not the installed app's `%APPDATA%\ks-works-utility\` — never edit or delete files there (the user's real settings); test an installed/packaged exe with `--user-data-dir=<scratch folder>`.
- In a sandboxed shell, launch Electron with `env -u ELECTRON_RUN_AS_NODE node_modules/.bin/electron .` — if `ELECTRON_RUN_AS_NODE=1` leaks in, Electron runs as plain Node and crashes on `app.commandLine`.
- ⚠ **The app runs `resources/*/*.exe` even in dev.** After changing any `python_worker/*.py`, rebuild the worker (`worker.py` → both workers; each is a whole folder) — commands and the load-bearing hidden imports: [build-workers](docs/modules/build-workers.md). `python_worker/hwp_worker.spec` is the source of truth for the hwp_worker hidden imports.
- Releases: say "릴리스" → project skill `.claude/skills/release/`.

## Architecture

Three cooperating process types, all on the local machine.

### 1. Express server (`server.ts`) — the core

Hosts all `/api/*` endpoints and serves the frontend. It runs in two modes via `startServer()`:
- **dev** (`NODE_ENV !== production`): creates a Vite dev server in middleware mode and listens on fixed port **3000**.
- **prod**: serves the static `dist/` build and listens on port **0** (OS-assigned random port, bound to `127.0.0.1`); the chosen port is returned to the Electron main process.

`startServer()` auto-runs at import time *unless* launched inside Electron (`process.versions.electron`), in which case `electron-main.ts` calls it explicitly and passes `app.getAppPath()` so static files resolve inside the asar.

Endpoints: each utility's routes are listed in its module doc. Legacy ones (`/api/compress`, `/api/image/*`) live inline in `server.ts`; newer utilities mount via `api-modules/` (`registry.ts` → `registerModules(app)`). Common endpoints:
- `POST /api/close` / `POST /api/minimize` — window controls; `minimize` dynamically `require("electron")` so the server still runs as plain Node. ⚠ `close` must quit through `app.quit()` inside Electron, never `process.exit` (skips the quit event → downloaded updates never install).
- `POST /api/open-folder` — opens a folder in Windows Explorer; used by the pale green "폴더 열기" result buttons (`OpenFolderButton`).

All temp work happens in `os.tmpdir()/pdf-compressor-temp`; entries older than a day are swept at startup (jobs killed mid-run leave them). Nothing is uploaded: every route takes the dropped files' absolute paths as small JSON. Shared server helpers are in `api-modules/shared.ts` (`tempDir`, `makeWorkDir`/`removeWorkDir`, `parseNdjson`, `runHwpWorkerJob`, `getHwpWorkerCommand`, `electronClipboard`, resource paths).

**NDJSON convention**: workers print one JSON object per line on stdout; the server pipes raw chunks through; the frontend reads with `readNdjson(response, onEvent)` from `src/api.ts` (a **line buffer**: chunk boundaries can split a JSON line, so the partial last line is carried over to the next chunk) — use it for new streaming utilities. `openFolder(path)` there backs every "폴더 열기" button.

### 2. Electron shell (`electron-main.ts` + `preload.ts`)

- Frameless, **non-transparent**, **non-resizable** `BrowserWindow`, designed at **1200×800** (centered; `useContentSize` — the frame's invisible 8px borders sit inside the window bounds, so size and place it by its *content*, see [widget](docs/modules/widget.md)). On a smaller work area the window shrinks and `webPreferences.zoomFactor` scales the page by the same factor, so the layout never reflows. Not transparent so Windows draws the native shadow, 1px border and (Win11) rounded corners like KS-Proof Reader; `nativeTheme.themeSource` follows the app theme so the shadow/border match it ([theme](docs/modules/theme.md)). The app root has a `brightness-125` in dark only. Window dragging is done with CSS `-webkit-app-region: drag` (`.draggable` / `.no-drag` in `src/index.css`), not native chrome.
- **미니 위젯** (`electron-widget.ts`, [widget](docs/modules/widget.md)): a second, transparent click-through window (the dock, `?view=dock` → `src/widget/Dock.tsx`); the app window is reused as the panel above it (body only). No taskbar button in widget mode; the app starts in the last mode.
- Forces `NODE_ENV=production`.
- `preload.ts` exposes **`window.electronAPI.getPathForFile(file)`** (Electron `webUtils`). This is load-bearing: it gives the renderer the **absolute path** of dropped files, which is how the app reads originals in place and writes results next to them. Also the auto-update bridge (`onUpdateStatus`/`getUpdateStatus`/`installUpdate`).
- Auto-update: NSIS per-user install + `electron-updater` against the public GitHub Releases of `great-yob/KS-Works-Utility`; an update modal (`src/components/UpdateNotice.tsx`) shows the release notes — write them for staff. Details: [auto-update](docs/modules/auto-update.md). **Bump `version` in `package.json` per release.**

### 3. Python workers (`python_worker/`)

Standalone PyInstaller **onedir** builds (`resources/<worker>/<worker>.exe` + `_internal/`; onefile cost ~1.2 s of unpacking per launch — see [build-workers](docs/modules/build-workers.md)) invoked by the server via `execFile`/`spawn`; they print NDJSON to stdout. **Never write relative-path debug/log files from the workers** — the CWD of a spawned worker in an installed app can be read-only, and an unguarded `open("foo.log","w")` kills the whole worker (this happened).
- `image_worker.exe` = `worker.py` (이미지 변환; also the metafile renderer `hwp_worker` imports).
- `hwp_worker.exe` = `hwp_worker.py` + every `hwp_*.py` / `ps_stitch.py`. One exe, several argument schemes: `--scan`/`--input …` (삽입그림 정리), `--merge-scan`/`--merge` (합본), `--cover-*` (표지), `--pdf-info`/`--pdf`/`--pdf-cleanup` (PDF 변환). The job commands are dispatched at the top of `hwp_worker.main()` and end with `os._exit` so an abandoned COM thread can't hold the process.
- Helper imports are **guarded** where a missing module must not break the core job (page map, rotation, link, cell fill, stitch) — which is also why a missing PyInstaller hidden import fails *silently*.

### Native binary path resolution (important pattern)

`api-modules/shared.ts` (`getResourcePath`/`getGhostscriptPath`/`getImageWorkerPath`/`getHwpWorkerPath`) detects packaging by checking whether `__dirname` contains `app.asar` / `resources\app`. When packaged it resolves against `process.resourcesPath` + `resources/...`; otherwise against `process.cwd()/resources/...`. electron-builder ships `resources/` as `extraResources` (see `package.json` `build`), so it lands **outside** the asar at runtime. If you add a native dependency, put it under `resources/<name>/` and it ships automatically.

### Frontend (`src/`)

Vite + React 19 + React Router + Tailwind v4 + `lucide-react`. Pages live in `src/pages/`; all talk to the server purely over `fetch` to relative `/api/*` URLs. Each page is a 4-panel layout (sidebar + 옵션 / 파일드롭 / 진행및결과), where the file-drop and progress-result panels are stacked vertically and the progress-result panel has a terminal-style log window; (목차 검토 alone puts the file-drop panel under its small 옵션 panel and gives the whole right side to the result); every panel has a small `ResetButton` (`src/components/ResetButton.tsx`) in its header. The progress panel takes most of the height (`grid-rows-[minmax(0,2fr)_minmax(0,5fr)]`; 삽입그림 정리, merger and PDF 변환 2fr/3fr, so their file lists have room). Multi-document pages share the progress graph in `src/components/RunProgress.tsx` (ring + lanes with `n / N` + step check boxes `StepChecks`, a ✓ on each finished step), which stays after the run; the result summary is a `[완료]` log line. Fonts are **bundled, not loaded from a CDN**: Pretendard 1.3.9 static (weights 300–800 that the UI uses, declared in `src/fonts.css`) and JetBrains Mono 400/500/600 (`@fontsource`) — a PC that blocks CDNs used to fall back to another font and re-wrap text; a new weight class (`font-thin`/`font-black`) needs its `@font-face` added there. Base font sizes were raised one step app-wide (body `text-base`/`text-sm`, nothing below 13px; panel titles `text-[15px] font-bold`) — keep new UI at that scale. Start, cancel and 폴더 열기 are the shared `StartButton`/`CancelButton`/`OpenFolderButton` (`src/components/ActionButtons.tsx`) — never hand-made. So are the cards, drop zones, option cards and file lists: `Panel`/`DropZone` (`Panel.tsx`; give every panel its `slot`, the module transition matches on it), `OptionCard`/`Segmented` (`Options.tsx`), `FileList.tsx`. Effects: `src/fx.ts` + the `ks-*` classes in `src/index.css` ([theme](docs/modules/theme.md) "Motion"). Drop zones show the accepted file with `FileIcon` (`AppIcons.tsx`) and say 첨부, not 드래그 (owner's wording). Dropdowns: `src/components/Dropdown.tsx`.

**Light/dark theme** (`<html data-theme>`; [theme](docs/modules/theme.md)): write UI for dark with the role colours — surfaces `bg-app`/`bg-panel`/`bg-well`/`bg-control`, then `bg-fill`/`border-line`/`text-ink`/`bg-shade/N`, never `bg-white/N`·`border-white/N`·plain `text-white` (they vanish in light; `text-white` only on saturated solid buttons). The module's own colour is `mod-*` (`text-mod-400`, `bg-mod-500/20`), set by `accent` in `src/modules/registry.tsx` — never a colour name in a page; success emerald, running/warning amber and error red keep their names. slate 50–600 and accent 100–400 auto-darken in light; `brightness-125` is dark-only. Settings (theme, widget, last mode) persist in `userData/settings.json` via `electronAPI.getSettings/setSettings` — not localStorage, whose origin changes with the random prod port.

**Log convention (`src/components/LogView.tsx`, used by the six older pages — 목차 검토 shows an errata table instead, see its doc)**: logs are `LogEntry[]` (`tag`/`text`/`tone` + optional `chip`/`chipTitle`/`chipTone`/`detail`), built with `log()` (or `fromText()` for the PDF server's `"[태그] 내용"` strings). `fail` rows get a red band + icon and `warn` rows an amber one; the toolbar shows `오류 N`/`주의 N` pills that filter to problem rows only. Per-item success lines (each converted picture, size/rotate/wrap details) are `detail: true` — hidden behind "자세히 (N줄)" so a long run shows only the summary and the problems. Write log text short (owner's rule: success short or absent, failures with the essentials only): one summary line per phase, names in chips/detail lines, no progress chatter (진행 상태 belongs in the status bar, not the log). **A page in a log says whose page it is** — `181쪽(한글)` in the 한글-only modules, `181쪽(한글) · 185p(PDF)` where there is a PDF (PDF 변환 · 목차 검토), built with `src/pageLabel.ts` ([hwp-pages](docs/modules/hwp-pages.md) "Pages in the log"), never a bare `N쪽`/`Np`. Image lines lead with a chip — that page label (`~` at the end = estimate), or a blue usage note (`채우기`) for images on no single page, or nothing when the page map failed.

**Portal module convention (how to add a utility)**: the sidebar + routing in `src/App.tsx` are data-driven from `src/modules/registry.tsx` (one `UtilityModule` entry per utility — `id`/`path`/`label`/`icon`/`accent`/`Component`; array order = sidebar order). Sidebar icons are colour SVG components in `src/components/AppIcons.tsx`, drawn to one set of rules (own-colour outline, one document / picture shape, one lime action colour with a black outline — see [theme](docs/modules/theme.md) "Sidebar icons"); add a new utility's icon there in the same style. Routing is `KeepAliveRoutes` in `App.tsx`: a visited page stays mounted and is only hidden, so switching modules keeps its state (mount effects run once). Pages report a running job with `useReportBusy(busy)` (dot under the widget dock icon), and a new id also goes into `MODULE_IDS` in `src/widget/shared.ts`. The backend mirror is `api-modules/registry.ts`: each `ApiModule` exposes a `register(app)` that mounts its `/api/*` routes. The 삽입그림 정리 (`src/pages/HwpImageConverter.tsx` + `api-modules/hwpImage.ts`) is the reference implementation. Full checklist: `docs/유틸리티_추가_가이드.md` — a new utility also gets a `docs/modules/<id>.md` and a row in the table at the top of this file.

**Result output / "폴더 열기"**: the renderer sends dropped files' absolute paths (from `electronAPI.getPathForFile`); results are written beside the originals. PDF compress → `압축_<name>.pdf`; image convert → `converted_jpg/` next to the sources; 삽입그림 정리 → `(변환) <name>.hwp(x)` (`(변환+링크) <name>.hwp(x)` + `링크 이미지/` with 링크 걸기); merge → `(합본) <폴더명>.hwp(x)` in the first document's folder; 표지 제작 → `- 표지.hwp` (clipboard cut, or beside the 원고); PDF 변환 → `<name>.pdf` beside each original (`(3-5p) <name>.pdf` / `(3p) <name>.pdf` with 페이지 선택); 목차 검토 writes nothing (no 폴더 열기). Each result panel has a green "폴더 열기" button calling `/api/open-folder`.
