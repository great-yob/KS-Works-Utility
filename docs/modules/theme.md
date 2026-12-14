# Light/dark theme (라이트/다크 모드)

Added 2026-12-14 (after v1.4.5). Owner decisions: **dark stays exactly as before**, light = KS-Proof Reader's LIGHT palette (`KS-Proof Reader/ui/styles/theme.py`), the log window is light too, default = dark, the switch is Proof Reader's `ThemeToggleButton` placed left of the window buttons.

## Files
- `src/index.css` — the whole colour system: role colours in `@theme` (dark values), the `[data-theme="light"]` override block, the `dark:`/`light:` custom variants, the `.theme-switching` transition.
- `src/theme.ts` — state: `applyInitialTheme()` (called in `main.tsx` before the first render, so no flash), `setTheme()`, `useTheme()`.
- `src/components/ThemeToggle.tsx` — the switch (port of `ui/widgets/theme_toggle.py`).
- `electron-main.ts` (`settings:get` sync / `settings:set`) + `preload.ts` (`getSettings`/`setSettings`) — persistence in `%APPDATA%\ks-works-utility\settings.json` (write-then-rename). The mini widget's settings will go in the same file.
- `src/assets/logo-light.png` — `logo.png` with the white "KS Works" letters recoloured `#1A1D23` (they vanish on white otherwise).

## How the colours work — write for dark, light follows
`<html data-theme="dark|light">`. Rules for any new UI:
- **Role colours** (dark value = the class they replaced, so dark is unchanged): `bg-app` (root), `bg-sidebar`, `bg-header`, `bg-panel` (the `<section>` cards), `bg-well` (options column card), `bg-raised` (modal), `bg-menu` (dropdown list), `bg-fill` / `bg-fill-strong` (was `bg-white/5` / `/10`), `border-line` / `border-line-strong` (was `border-white/5` / `/10`). Light: white surfaces on `#F6F7F9`, fills `#F2F4F7`/`#E9EDF2`, borders `#E3E7EC`/`#CBD2DA`.
- **`ink`** = foreground/overlay colour (white in dark, `#1A1D23` in light): `bg-ink/[0.04]`, `text-ink/40`, `ring-ink/15`, `stroke-ink/10`, and `text-ink` for bright text. **Never `bg-white/N` / `border-white/N` / plain `text-white` for content** — they disappear on white. `text-white` is only for text on saturated solid buttons (`bg-emerald-600`, `bg-teal-600`, `bg-red-500`); `bg-white` only for switch knobs.
- **`shade`** = recessed areas (black in dark, `#D5DBE3` in light): `bg-shade/30` log window ≈ `#F2F4F7` on a white card. Modal backdrops keep real `bg-black/60`, shadows keep `shadow-black/N`.
- **slate 50–600 and accent shades 100–400 are re-mapped in light** (`index.css`): slate-200 → `#1A1D23`, 300 → `#3A414D`, 400 → `#586172` (text_sub), 500 → `#8A93A1` (muted), 600 → `#B6BDC7` (dim); accents 100/200 → 800, 300 → 700, 400 → 600 (Tailwind's own values). So `text-slate-400` / `text-emerald-300` need nothing extra. Consequences: the remap also hits `bg-*`/`border-*` of those shades (amber-400 progress bars become amber-600 in light — intended), and **a slate 50–600 used as a background turns dark in light** → add a `light:` class (e.g. the 이미지 변환 switch: `bg-slate-700 light:bg-line-strong`). A new accent hue needs its 100–400 remap added.
- **brightness-125 is dark-only** (`dark:brightness-125` on the root). Fixed colours that must look exact in dark are stored ÷1.25 (CoverBoard/CoverMaker `cover-*`, the toggle's dark palette); light uses the original values.
- Tailwind v4 emits a theme variable only when a utility uses it — colours used as raw SVG `fill`/`stroke` (CoverBoard sheet/trim/spine, the cover icon's light outline) live as plain `--cover-*` variables in `:root`, not in `@theme`.
- Glow blobs behind the app are hidden in light (`light:hidden`), as in Proof Reader.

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
- `backgroundColor` (shown only before the first paint): dark `#181C24` (= `#13161d` × 1.25, what the filtered page shows), light `#F6F7F9`.
- Verified in the real app (both themes): rounded corner, border and shadow at the window edge.
- **The page is smaller than the window bounds** (found 2026-12-14 while building the widget): such a window keeps invisible 8 px resize borders left/right/bottom *inside* its bounds, so `width: 1200, height: 800` gave a **1184×792 page** (`innerWidth`/`innerHeight`, measured) — every release built on f72dca5 would have laid out 16×8 px short. Fixed with `useContentSize: true` (page 1200×800, window bounds 1216×808). Place this window by **content** bounds (`getContentBounds`/`setContentBounds`). Also: `setBounds`/`setContentBounds` on a *non-resizable* window on Windows shrinks it by that frame (992×744 asked → 976×736 page) — `electron-widget.ts` `placeExact()` makes it resizable for that one call; `setPosition` keeps the size. Details: [widget](widget.md).
- Only the app window gets `setBackgroundColor` on a theme change — on the widget's transparent dock window it painted the whole click-through margin (a pale box in light mode).
