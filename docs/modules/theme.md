# Light/dark theme (라이트/다크 모드)

Added 2026-12-14 (after v1.4.5). Owner decisions then: dark stays as it was, light = KS-Proof Reader's LIGHT palette (`KS-Proof Reader/ui/styles/theme.py`), the log window is light too, default = dark, the switch is Proof Reader's `ThemeToggleButton` placed left of the window buttons.

## Files
- `src/index.css` — the whole colour system: role colours in `@theme` (dark values), the `[data-theme="light"]` override block, the `dark:`/`light:` custom variants, the `.theme-switching` transition.
- `src/theme.ts` — state: `applyInitialTheme()` (called in `main.tsx` before the first render, so no flash), `setTheme()`, `useTheme()`.
- `src/components/ThemeToggle.tsx` — the switch (port of `ui/widgets/theme_toggle.py`).
- `electron-main.ts` (`settings:get` sync / `settings:set`) + `preload.ts` (`getSettings`/`setSettings`) — persistence in `%APPDATA%\ks-works-utility\settings.json` (write-then-rename). The mini widget's settings will go in the same file.
- `src/assets/logo-light.png` — `logo.png` with the white "KS Works" letters recoloured `#1A1D23` (they vanish on white otherwise).

## Surfaces (redesign 2026-12-23, owner: "맥북의 전문가툴")
Five layers, each one step nearer the hand. Depth comes from these layers, one hairline and one shadow each — no decorative glow (the blurred blobs behind the app are gone). **Buttons and option cards (`.ks-opt`, sidebar thumb, dropdown) have nothing outside their border** — no drop shadow, no ring in the module colour when selected (owner, 2026-12-23); selected = fill + border + mark. Keyboard focus is the one ring there is: `:focus-visible` in `index.css`, 2 px in the module colour drawn inside the border (Electron's default is orange `rgb(229,151,0)` and shows up after any key press, e.g. a screenshot shortcut); the start button has it outside.

| Layer | Token | dark (stored; shown ×1.25) | light | What |
|---|---|---|---|---|
| window frame | `chrome` | `#181a1d` | `#f8f9fb` | sidebar + header, one L-shaped piece |
| canvas | `app` | `#0f1012` | `#e8ebef` | the darkest: `.ks-canvas`, rounded top-left, inset shadow |
| card | `panel` / `panel-top` | `#1d1f23` | `#ffffff` | `Panel` — title bar + body |
| recessed | `well` | `#121316` | `#f3f5f8` | file lists, log, drop zones, result frames |
| touchable | `control` / `control-hover` | `#292b31` | `#ffffff` | option cards, dropdowns, file tiles |

- **Shared parts, never hand-made in a page**: `Panel` · `GroupTitle` · `DropZone` (`src/components/Panel.tsx`), `OptionCard` · `Segmented` (`Options.tsx`), `FileList` (`FileList.tsx`). Round mark = pick one, square mark (`check`) = on/off. A `Panel` needs its `slot` (`options` / `files` / `pages` / `result`): that is what the module transition matches between pages.
- Dark greys are neutral (Tailwind's slate is bluish; 200–600 are overridden in `@theme`). Shadows are `--sh-panel/well/control/canvas/pop`, one set per theme.
- Selected option: module-coloured fill and border, text `ink`. `--color-mod-label` cannot be used as `var()` in plain CSS — `@theme inline` does not emit it.
- `bg-sidebar` / `bg-header` no longer exist.

## Motion (2026-12-23)
All effects use `--ease-out`, `--ease-spring` and 0.1–0.45 s; `ks-*` classes in `src/index.css`, the rest in `src/fx.ts`.
- **Module switch** = the View Transitions API through `withPageTransition(navigate)`. Panels are named by `slot`, so a card *becomes* the next module's card (moves and resizes) instead of blinking; the sidebar highlight slides and changes colour. The callback waits for `pageArrived()` because the router renders inside a React transition (300 ms fallback). Measured: new page 53–116 ms after the click; 12 clicks 40 ms apart settle on the last one.
  - Named groups are captured **outside** the root's `brightness-125`, so dark re-applies the filter on them; without it the cards go dark for the length of the switch.
  - Groups lose the card's own shadow → `box-shadow: var(--sh-panel)` on the group, except 표지 제작's `pages` (it has no partner on other pages and showed as an empty grey box).
- **Entrances run once.** Keep-alive hides pages with `display: none`, and a CSS animation starts over each time the page is shown. One-shot effects therefore use `element.animate` with a `WeakSet` guard, as a `ref`: `rowIn` (file rows, 38 ms apart), `tileIn` (single file card, 폴더 열기; grows at most 10 px a side, the panel's padding is 14).
- **Attaching files**: dragging over → the dashes run, the area lights up under the cursor and the panel gets a module-coloured edge; dropped → a ripple from the drop point, the edge flashes, rows land one by one, and `✓ N개 첨부됨` stands beside the title for 2.4 s. The chip is the confirmation for people who looked away or used the file dialog.
- **Start button** (`StartButton`): when it becomes ready it pops, the other panels dim to 45 % for 0.9 s, then a lime halo breathes and the ▶ nudges until it is pressed. The halo is narrow (~8 px; the first 25 px version was too wide) and the light that sweeps over the button runs **only while hovered** (owner, 2026-12-23), on any enabled start button. `calm` = enabled but quiet: every `다시 …`, and the less important of two buttons (표지 제작). It must not call when the job is already done, or the eye goes there instead of to the result.
- `prefers-reduced-motion`: no movement, the halo is steady. Test pages in a **foreground** tab: several headless tabs at once throttle painting and give half-finished frames (a grey label on the lime button, a chip without its ✓).

## How the colours work — write for dark, light follows
`<html data-theme="dark|light">`. Rules for any new UI:
- **Role colours**: the five surfaces above, `bg-raised` (modal), `bg-menu` (dropdown list), `bg-fill` / `bg-fill-strong` (was `bg-white/5` / `/10`), `border-line` / `border-line-strong` (was `border-white/5` / `/10`). Light fills `#F2F4F7`/`#E9EDF2`, borders `#E0E4EA`/`#CBD2DA`.
- **`ink`** = foreground/overlay colour (white in dark, `#1A1D23` in light): `bg-ink/[0.04]`, `text-ink/40`, `ring-ink/15`, `stroke-ink/10`, and `text-ink` for bright text. **Never `bg-white/N` / `border-white/N` / plain `text-white` for content** — they disappear on white. `text-white` is only for text on saturated solid buttons (`bg-emerald-600`, `bg-teal-600`, `bg-red-500`); `bg-white` only for switch knobs.
- **`shade`** = recessed areas (black in dark, `#D5DBE3` in light): `bg-shade/30` log window ≈ `#F2F4F7` on a white card. Modal backdrops keep real `bg-black/60`, shadows keep `shadow-black/N`.
- **slate 50–600 and accent shades 100–400 are re-mapped in light** (`index.css`): slate-200 → `#1A1D23`, 300 → `#3A414D`, 400 → `#586172` (text_sub), 500 → `#8A93A1` (muted), 600 → `#B6BDC7` (dim); accents 100/200 → 800, 300 → 700, 400 → 600 (Tailwind's own values). So `text-slate-400` / `text-emerald-300` need nothing extra. Consequences: the remap also hits `bg-*`/`border-*` of those shades (amber-400 progress bars become amber-600 in light — intended), and **a slate 50–600 used as a background turns dark in light** → add a `light:` class (e.g. the 이미지 변환 switch: `bg-slate-700 light:bg-line-strong`). A new accent hue needs its 100–400 remap added.
- **brightness-125 is dark-only** (`dark:brightness-125` on the root). Fixed colours that must look exact in dark are stored ÷1.25 (CoverBoard/CoverMaker `cover-*`, the toggle's dark palette); light uses the original values.
- Tailwind v4 emits a theme variable only when a utility uses it — colours used as raw SVG `fill`/`stroke` (CoverBoard sheet/trim/spine/edge) live as plain `--cover-*` variables in `:root`, not in `@theme`.

## Module colours (2026-12-23, owner asked for a review of all seven)
One colour per module, chosen in **one place**: `accent` in `src/modules/registry.tsx`. Pages write `text-mod-400` / `bg-mod-500/20` / `accent-mod-500` (shades 200–600), never a colour name; the real colour comes from the nearest `data-accent` attribute, which `KeepAliveRoutes`, the sidebar link and the dock button set. `src/index.css` maps each name to its Tailwind palette (`@theme inline` + `[data-accent="…"]`), so the light remap follows by itself, and `LogView` needs no colour prop. A `mod-*` class outside a `data-accent` element has no colour.

| Module | Colour | Why |
|---|---|---|
| 삽입그림 정리 | emerald | the green of its picture icon |
| 한글 합본 | blue | 한글 document blue |
| 표지 제작 | yellow | the book's spine |
| PDF 변환 | rose | PDF red (unchanged) |
| 목차 검토 | cyan | owner's pick; its icon is a **white** sheet (paper is white, owner 2026-12-23) with cyan TOC lines, a dark-cyan title and fold/outline (`C.toc`) — grey lines were tried and fade at 30 px |
| PDF 압축 | orange | PDF family, pressing |
| 이미지 변환 | purple | a picture of many colours |

- **Why it changed**: teal–emerald and blue–indigo looked alike. Closest pair, OKLab distance × 100 (dark shade 400 / light 600): **6.0 / 5.6 before → 13.9 / 11.8 now**. Tried and dropped: amber for 표지 next to orange (7.6 in light), lime for PDF 압축 (close to 삽입그림 정리 and to the success green), red for PDF 변환 (9.2 from orange, and it is the error colour), fuchsia for 이미지 변환 (leans to the PDF rose).
- **Not module colours, keep their names**: success and 폴더 열기 (pale) = emerald, running and warnings = amber, errors = red, 후처리 lane in PDF 변환 = sky. 한글 합본's `합본 완료` is emerald on a blue page on purpose.
- Light `yellow-400` is `oklch(63% 0.15 73)`, not the palette's 600: that has 2.9:1 on white, the other module colours 3.6 or more.
- **Dark rose has its own values** (owner: the PDF 변환 colour looked muddy in dark): the page's `brightness-125` lifts Tailwind's rose-400 to a pink `#FF7C9E`; `oklch(67% 0.22 22)` shows as `#FF5969`, a clear red like the PDF icon — for icons, borders, checks and the ring only. As text it was hard to read (4.7:1 on a selected card; the other modules 6.5–9), so text uses `mod-300` = `oklch(84% 0.095 18)` (11.6:1), in the sidebar through `mod-label` (= `mod-400` for every other module). Judge a dark colour by what is **on the screen after the filter**, not by its palette name. Light is untouched.
- A new module: pick a hue well away from these seven, add its `[data-accent]` line and (if missing) its light 100–400 remap in `index.css`, then the name in `src/modules/types.ts`.

## The three buttons (2026-12-23, owner: the same in every module)
`src/components/ActionButtons.tsx`; never write one of these by hand in a page.
- **`StartButton`** (시작 · 다시 · 표지 생성): the most visible thing on the page. Colours `go` / `go-hover` / `on-go` in `index.css`: **dark = lime with black text, light = black with lime text**. Lime is the icons' action colour and no module's colour. Compared on real pages in both themes: the old amber (blends with 표지 yellow, PDF 압축 orange, the running bars and warnings), lime in both (sinks into the white page), white/black (loses the colour).
- **`CancelButton`**: red, in the 진행 및 결과 title row left of 초기화, only while running. 한글 합본 had a small grey one beside the bar. 표지 제작, PDF 압축 and 이미지 변환 have no cancel (short jobs, no cancel route in the server).
- **`OpenFolderButton`**: pale green with a thin border — the owner does not count it as an important button. 목차 검토 has none (it writes no file).
- 표지 제작's `생성 / 복사 완료` keeps KS-AutoCover's mint outline: it says the cover is on the clipboard.

## Attach areas (2026-12-23, v1.6.1)
Every drop zone shows the file it takes, drawn like the sidebar icons: `FileIcon` (`AppIcons.tsx`) `kind` = `hwp` (삽입그림 정리 · 한글 합본 · 표지 제작 · PDF 변환), `pdf` (PDF 압축), `pic` (이미지 변환), both documents in 목차 검토. 48 px above the text (표지 제작 44 px beside it); the attached file's row in 표지 제작 and PDF 압축 uses the same icon. The small cloud in the panel title stays in the module colour. The zone itself is `DropZone` (dashes are an SVG so they can run); PDF 압축 and 이미지 변환 take a drop only while empty.

## Toggle
60×32 track, 26 px thumb, sun → moon morph rotating 180° over 0.8 s (InOutQuart), exactly the Proof Reader geometry. Like the original, the theme switches at the click and the animation runs in the *new* palette (track = palette border → accent, hover border_strong → accent_hover; thumb white → `#2A2F38`; icon text_sub → text). Dark values are Proof Reader DARK ÷1.25. `.theme-switching` (0.45 s colour transition on everything while switching) excludes `.theme-toggle`, which repaints itself every frame.

## Persistence — why not localStorage
The packaged server listens on port 0, so the page origin (`http://localhost:<random>`) — and its localStorage — changes every launch. Settings live in the main process; the renderer reads them **synchronously** (`ipcRenderer.sendSync('settings:get')`) so the theme is set before the first paint. In a plain browser (`npm run dev`, fixed port 3000) `theme.ts` falls back to localStorage. `?theme=light|dark` in the URL applies to that page only and is not saved (used for screenshots).

## Verification (2026-12-14)
- Headless Chrome over CDP against `npm run dev`, 1200×800, every page × both themes, plus states injected into the pages' React state (running / done / error logs with every tone and chip, merger/PDF file lists with every status, progress, CoverBoard with a spine, dropdown open, update modal and pill).
- **Dark is pixel-identical to v1.4.5** except the new toggle: 6 idle pages and 11 state screens diffed against a `git stash` baseline (the one other difference was the PDF 압축 progress number ticking 9% → 10%).
- Real Electron: no settings file → dark; click → light; `settings.json` = `{"theme":"light"}`; relaunch → light.

## Window border/shadow (adopted 2026-12-14)
Electron 42 on Windows 11: a **frameless, non-transparent** `BrowserWindow` (even `resizable: false` — still not resizable, measured) gets the DWM drop shadow, Win11 rounded corners (~8 px) and the 1 px system border — the same look Proof Reader gets via `DwmExtendFrameIntoClientArea` + `DWMWA_WINDOW_CORNER_PREFERENCE`. A `transparent: true` window (the main window up to v1.4.5, with CSS `rounded-2xl` corners) gets none of these. So the main window is now `transparent: false` and the CSS rounding is gone (root and the update modal's backdrop) — DWM clips the corners. Windows 10: shadow, square corners.
- **Per-theme border/shadow**: `nativeTheme.themeSource` is set to the app theme at start (`savedTheme()` in `electron-main.ts`) and on every `settings:set` with a theme. Windows draws a dark-mode window's shadow/border darker — measured on a `#808080` backdrop: pixel beside the window `#5F5F5F` (dark) vs `#717171` (light). A custom border colour (`DWMWA_BORDER_COLOR`, Proof Reader's exact per-theme colour) has no Electron API (would need FFI) — not needed. Nothing in the page uses `prefers-color-scheme` (the `dark:` variant is the `data-theme` attribute), so `themeSource` changes nothing inside the page.
- `backgroundColor` (shown only before the first paint; `WINDOW_BG`) = the canvas as the screen shows it: dark `#131417` (`#0f1012` × 1.25), light `#E8EBEF`.
- Verified in the real app (both themes): rounded corner, border and shadow at the window edge.
- **The page is smaller than the window bounds** (found 2026-12-14 while building the widget; the first fix did not work and shipped in v1.4.6 — wrapped option text): such a window keeps invisible 8 px resize borders left/right/bottom *inside* its bounds, so `width: 1200, height: 800` gave a **1184×792 page** (`innerWidth`/`innerHeight`, measured) — layout 16 px narrower than designed, so text that fitted on one line (e.g. the 추가 기능 descriptions) wrapped. `useContentSize: true` and a pre-show `setContentSize` have **no effect** on this frameless window. What works: `setContentBounds` on `ready-to-show` while the window is `resizable` (then `setResizable(false)`) → page exactly 1200×800 (also at zoom 0.88). Always verify `innerWidth × innerHeight` at start, not only after a mode switch. **Minimize → restore shrinks it again** (the reason v1.4.7 still wrapped for staff, who minimize with the – button and restore from the taskbar): each cycle took 16×8 off the page — 1200×800 → 1184×792 → 1168×784, dev and installed alike — and v1.4.9 still lost 16×8 through another, unidentified path — so `electron-widget.ts` `keepSize()` now checks the size on every `resize` / `show` / `restore` and puts it back (or, failing that, scales the page with zoom so the layout stays at the design size); see [widget](widget.md). Test min/restore and a forced `SetWindowPos` shrink too. Place/measure this window by **content** bounds (`getContentBounds`/`setContentBounds`). Also: `setBounds`/`setContentBounds` on a *non-resizable* window on Windows shrinks it by that frame (992×744 asked → 976×736 page) — `electron-widget.ts` `placeExact()` makes it resizable for that one call; so does repeated `setPosition` (see widget.md, Window effects). Details: [widget](widget.md).
- Only the app window gets `setBackgroundColor` on a theme change — on the widget's transparent dock window it painted the whole click-through margin (a pale box in light mode).

## Sidebar icons (redrawn 2026-12-15, v1.4.9)
`src/components/AppIcons.tsx`, used by the sidebar (30 px), the widget dock and widget settings (26 px). The old set mixed styles (the 표지 icon a landscape crop-marked sheet, dark-ringed badges that turned into black rings on white) and white parts vanished in light. Owner's choices, from rendered comparisons (both themes, 30 px + 4×):
- **Outline A**: every coloured shape gets a 1.0 (24-grid) outline in a **darker tone of its own colour** (HWP `#005FB3`, PDF `#B42A27`, picture `#2A8577`, book `#B36B00`) — rejected: one navy outline (B), per-theme light/dark outline (C).
- **One action colour, lime `#C5EB3B`, outlined black `#0B0E14`** — for the round badge (합본 +, 이미지 변환 →) and the arrows (PDF 변환, PDF 압축); rejected yellow (clashes with the sun / 표지 orange) and mint (same as the picture's sky). In dark the black outline sinks into the background, like a cut-out.
- **Arrows**: thin shaft (1.4) + **filled triangle head**, black outline under the lime — the first thick open-chevron arrows had unreadable heads. Black layers are drawn first so the shaft–head joint has no seam.
- **One document shape** (16×20, folded corner) for HWP and PDF, same size when two are shown; **one picture shape** (16×15, nearly square — the 3:2 one was "too wide").
- 삽입그림 정리: small HWP behind, **big picture in front** (the picture is the subject), no badge. 표지 제작: **isometric book**, no badge (the ↔ badge "had nothing to do with the function") — white front with a **red** title band, **orange** spine, page block on top, **blue** outline (toned to the set's blue/red; owner's pick among orange/blue/red/navy books), a thick spine (5.0 × 30°) and **rounded outer corners** (`roundPoly`, the faces are clipped to the rounded silhouette) like the other icons. A fully isometric set (standing panels) was drawn and declined — skewed glyphs read worse at 30 px. PDF 변환: HWP and PDF overlapped, the arrow runs from the HWP and its head comes down over the middle of the PDF (not its edge). PDF 압축: a **squashed PDF between two arrows** pressing from top and bottom (the badge with inward chevrons/diagonal arrows did not read as compression).
- A squashed document is redrawn at its squashed size (only the glyph is scaled), so its outline keeps its width.
