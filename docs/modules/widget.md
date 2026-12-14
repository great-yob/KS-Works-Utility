# 미니 위젯 (dock mode)

A macOS-Dock-style mode: the app shrinks to a bar of module icons at the bottom of the screen; clicking an icon opens that module's page (body only, no header/sidebar) just above the bar. Owner-approved design (2026-12-14); built the same day on Electron 42.

Code: `electron-widget.ts` (main process: windows, placement, IPC) · `src/widget/shared.ts` (constants/types shared by both processes — no React imports, it is bundled into the main process) · `src/widget/useWidget.ts` (renderer hooks + busy store) · `src/widget/Dock.tsx` (the dock page, `?view=dock`) · `src/widget/WidgetSettings.tsx` (settings modal/panel) · `src/App.tsx` (panel mode, keep-alive routes, header buttons) · `preload.ts` `electronAPI.widget`.

## Behaviour (owner's spec)
- App header, left: `[미니 위젯 | ⚙]`. 미니 위젯 → widget mode. ⚙ → settings modal (also has 미니 위젯으로 전환). Both only in Electron (`hasWidget()`).
- Dock: grip (drag to move) · ⚙ next to the grip (same small non-magnifying button style; menu: 설정 · 앱으로 전환 · 화면 모드 [다크/라이트 toggle, the menu stays open] · [업데이트] · 종료) · module icons (hover = magnify + name tooltip; click = open/fold that module). Owner asked 2026-12-14: ⚙ must behave like the move button, not like a module, and sit beside it rather than at the right end. Opened module's icon gets its accent tint; a module with a running job gets a dot under its icon. No file drop onto icons.
- Settings: position (starts bottom-centre above the taskbar; drag anywhere; remembered; 중앙 하단으로 되돌리기) · 항상 위 (default on) · which modules (≥1) and their order (drag the row grip) · 기본값으로. Saved immediately (`widget.configure`), both windows follow.
- Taskbar button only in app mode (`setSkipTaskbar`). The app starts in the mode it was last in (`settings.json` `mode`).
- Visited module pages stay mounted (keep-alive) in both modes — switching modules (sidebar or dock) keeps attached files, running jobs and logs.

## Two windows
- **Dock** — its own small window: `transparent`, frameless, `skipTaskbar`, `hasShadow: false`, `parent: main` (so the dock is always above the panel — tooltips/menu are never covered), `alwaysOnTop` = 항상 위, `backgroundThrottling: false`. Size `dockWindowSize(n)`: the bar plus transparent margins — `head` 240 above (magnified icons, tooltip, ⚙ menu), `foot` 240 below (menu/tooltip flip down when the bar is near the top of the screen), `side` 48 (the bar widens while magnifying). The bar sits at window `(side, head)`; `barRect()` in the main process and the dock page must agree. The default position puts the bar 12 px above the work area bottom, so the `foot` margin hangs over the taskbar/off-screen — invisible and click-through.
- **Panel** = the app window itself, reused: in widget mode `App` hides glows, sidebar, header, update modal; the window is placed above the bar (below it if there is more room there), centred on the bar, page size 992×744 (= the app body at 1200×800) or 480×740 for settings, `zoomFactor` reduced when the screen space is smaller. Same window and same React tree → going back to the app keeps everything. Folding = `main.hide()`.
- State `{mode, panel}` lives in the main process and is pushed to both windows (`widget:state`). The panel is shown only after the page says it painted the new state (`widget:rendered`, 16 ms after the route matches; 400 ms fallback) so the previous module never flashes.

## Click-through (measured)
- The dock ignores the mouse (`setIgnoreMouseEvents(true, {forward: true})`) except while the cursor is over the bar or the menu: the page gets forwarded mouse moves, checks `closest('[data-hit]')` (bar + 10 px), and calls `widget.setInteractive`. It re-sends at most every 300 ms; the main process applies only changes and, while interactive, polls the cursor every 250 ms and drops back to click-through when it left the dock window.
- Forwarding is driven by a low-level mouse hook: **`SetCursorPos` does not trigger it** (tests must move the cursor with real input — `mouse_event`/`SendInput`). Pressing where the window is click-through hits the window below (a test drag once landed in Excel).
- `forward` is re-applied on every dock `show` (`!interactive`), because the one set at window creation is not reliable.

## Dragging the dock (measured)
- `-webkit-app-region: drag` on the grip did **not** move this transparent, mouse-toggling window. Instead: grip `pointerdown` → `setPointerCapture` + `dock:drag-start`; the main process follows `screen.getCursorScreenPoint()` every 8 ms with `dock.setPosition` until `dock:drag-end` (pointerup / pointercancel / lostpointercapture; also dock `blur`). The panel follows through the dock's `move` event. On release the position is saved; a bar dropped (almost) off every screen goes back to bottom-centre.
- Magnification only runs while the cursor is over the module icons (the grip and ⚙ never grow). Over the grip it widened the bar and slid the grip out from under the cursor, so presses missed it (measured).

## Window sizing pitfalls (measured, Electron 42, Windows 11)
- The app window (frameless, **not** transparent, for the native shadow — see [theme](theme.md)) has invisible 8 px resize borders inside its bounds: its page was 16×8 px smaller than its bounds. `useContentSize` does nothing; at start `setContentBounds` runs on `ready-to-show` (see theme.md); afterwards it is placed by content bounds. **Minimize → restore shrinks the window by 16×8 every time** (measured, dev and installed) → `main.on('restore')` re-places it at `appSize` (app mode) or the panel's layout. Entering widget mode remembers only the app window's *position*; returning uses `appSize`, so a size that went wrong never carries over.
- **Zoom is per host** (Chromium keeps and restores it, even across launches). The panel's `setZoomFactor` therefore (a) would shrink the dock page → the dock loads from `127.0.0.1` while the app is on `localhost`, and (b) came back on the next start (measured: set 0.88, next run with zoom 1 still rendered at 0.88) → the app sets its zoom explicitly on `did-finish-load` in app mode.
- `setBounds`/`setContentBounds` on a **non-resizable** window shrinks it by that frame (asked 992×744 → page 976×736; back to the app 1200×800 → 1184×792). `placeExact()` sets `resizable` true for that call. `setPosition` keeps the size, so moving the panel while dragging uses it (no style toggling at 60+ Hz).
- `setAlwaysOnTop` on a window that has never been shown is lost on its first `show()` (widget-mode start → first panel was not on top). `reveal()` re-applies it after `show()`.
- Alt+F4 on the panel would destroy the app window (nothing left for the dock to open) — in widget mode `close` is turned into fold. `/api/close` (`app.quit`) still quits. A page calling `window.close()` is not cancellable in Electron (no page does).
- Theme changes must not `setBackgroundColor` the dock (paints the transparent margin).

## Busy dots
Pages call `useReportBusy(busy)` (`src/widget/useWidget.ts`); `App` wraps every page in `ModuleIdContext` so pages need not know their id. The set of busy ids goes to the main process (`widget:busy`) and on to the dock. A new utility's page should call it with its "job running" flag.

## Keep-alive and hidden pages
`KeepAliveRoutes` renders every visited module, hiding the inactive ones (`hidden`). Consequences: a page's mount effects run once (first visit), not on every visit; anything measured while hidden is 0 — `LogView` re-scrolls to the bottom when it becomes visible again (ResizeObserver).

## Tests (2026-12-14, real app, CDP on `--remote-debugging-port`)
**Never touch the real user data** (`%APPDATA%\ks-works-utility\` — `settings.json`, `Preferences`). It holds the staff member's own 미니 위젯 settings; deleting `settings.json` during testing once wiped them (2026-12-14, reported as an update reset). A dev run (`!app.isPackaged`) now uses `%APPDATA%\ks-works-utility-dev\`; run an installed or `release_build/win-unpacked` exe only with `--user-data-dir=<scratch folder>`. Updates themselves keep userData (NSIS `deleteAppDataOnUninstall: false`).
Mode switching both ways and on restart; taskbar button absent in widget mode; panel exact size and placement (above, below near the top, zoom 0.94 mid-screen); keep-alive; fold by icon/Esc/Alt+F4; settings (module subset keeps the bar centre, reorder, 항상 위, defaults, reset position); theme sync between windows; light dock; real-input hover, click-through and drag. Scripts were throwaway (scratchpad); drive the dock page with CDP `Input.dispatchMouseEvent` for clicks and real `mouse_event` input for anything that depends on click-through.
