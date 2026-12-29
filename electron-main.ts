import { app, BrowserWindow, dialog, ipcMain, nativeTheme, screen } from 'electron';
import path from 'path';
import os from 'os';
import fs from 'fs';
import { autoUpdater } from 'electron-updater';
import { setupWidget } from './electron-widget';

// Append-only diagnostic log for auto-update events (handy for support/QA).
// Lives in userData (e.g. %APPDATA%\ks-works-utility\ksworks-update.log) once the
// app is ready, falling back to the OS temp dir before then.
function updateLogPath(): string {
  try {
    return path.join(app.getPath('userData'), 'ksworks-update.log');
  } catch {
    return path.join(os.tmpdir(), 'ksworks-update.log');
  }
}
function logUpdate(line: string) {
  try {
    fs.appendFileSync(updateLogPath(), `[${new Date().toISOString()}] ${line}\n`);
  } catch {
    /* logging must never crash the app */
  }
}

// Saved user settings (theme now; the mini widget later): %APPDATA%\ks-works-utility\settings.json.
// Not the page's localStorage: the prod server listens on a random port, so the page's origin —
// and with it localStorage — changes on every launch.
function settingsPath(): string {
  return path.join(app.getPath('userData'), 'settings.json');
}
function readSettings(): Record<string, unknown> {
  try {
    const parsed = JSON.parse(fs.readFileSync(settingsPath(), 'utf8'));
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}
function writeSettings(patch: unknown) {
  if (!patch || typeof patch !== 'object' || Array.isArray(patch)) return;
  const next = { ...readSettings(), ...(patch as Record<string, unknown>) };
  // Write-then-rename so a crash mid-write can't leave a half file (which would reset every setting).
  const file = settingsPath();
  const tmp = file + '.tmp';
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(tmp, JSON.stringify(next, null, 2));
  fs.renameSync(tmp, file);
}
ipcMain.on('settings:get', (e) => { e.returnValue = readSettings(); });
ipcMain.handle('settings:set', (_e, patch) => {
  writeSettings(patch);
  const theme = (patch as { theme?: unknown } | null)?.theme;
  if (theme === 'dark' || theme === 'light') applyWindowTheme(theme);
  broadcastSettings();
});
// Every window (app/panel + the widget's dock) follows the saved settings — theme, widget config.
function broadcastSettings() {
  const s = readSettings();
  for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed()) w.webContents.send('settings:changed', s);
}

// The window itself follows the app theme: Windows 11 draws the native shadow and 1px border
// darker for a dark-mode window (nativeTheme 'dark' → measured #5F5F5F next to the window vs
// #717171 for 'light' on a #808080 backdrop) — Proof Reader sets its DWM border per theme the same way.
// backgroundColor only shows before the page paints: the app colour (dark one ×1.25, the page's brightness-125).
type AppTheme = 'dark' | 'light';
const WINDOW_BG: Record<AppTheme, string> = { dark: '#131417', light: '#E8EBEF' };
function savedTheme(): AppTheme {
  return readSettings().theme === 'light' ? 'light' : 'dark';
}
// Only the app window: the widget's dock is a transparent window — a background colour would paint
// its whole click-through margin (seen in light mode as a pale box around the dock).
let appWindow: BrowserWindow | null = null;
function applyWindowTheme(theme: AppTheme) {
  nativeTheme.themeSource = theme;
  if (appWindow && !appWindow.isDestroyed()) appWindow.setBackgroundColor(WINDOW_BG[theme]);
}

// A development run (`electron .`, npm run dev:electron) gets its own userData folder. Same app name
// otherwise → it shared the installed app's settings.json, Chromium prefs (per-host zoom) and logs, and
// test clean-up deleted a user's real 미니 위젯 settings (2026-12-14). Must run before the app is ready.
if (!app.isPackaged) app.setPath('userData', path.join(app.getPath('appData'), 'ks-works-utility-dev'));

// One app at a time. The lock belongs to the userData folder, so it must come after the line above: a
// development run and the installed app don't block each other. The second process only tells the first
// one ('second-instance') and quits — see the end of this file.
const isFirstInstance = app.requestSingleInstanceLock();
let raiseApp: (() => void) | null = null;

// Force production environment in Electron so Vite dev server isn't started
process.env.NODE_ENV = 'production';

// We import the bundled server.cjs in production
import { startServer } from './server';

// Re-check for updates every 6 hours while the app stays open (utility apps are long-lived).
const UPDATE_POLL_MS = 6 * 60 * 60 * 1000;

/**
 * Wires electron-updater to the renderer. All user-facing update state is pushed
 * over the `update:status` channel so the UI can show Korean status text, and the
 * renderer can trigger a check / install via `update:check` / `update:install`.
 */
function setupAutoUpdater(win: BrowserWindow) {
  // Download in the background; if the user never clicks "재시작", install on quit.
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  // Capture electron-updater's internal logs to the diagnostic file too.
  autoUpdater.logger = {
    info: (m?: any) => logUpdate('[info] ' + m),
    warn: (m?: any) => logUpdate('[warn] ' + m),
    error: (m?: any) => logUpdate('[error] ' + m),
  };
  logUpdate(`updater started, current version=${app.getVersion()} packaged=${app.isPackaged}`);

  // The last status is kept so a renderer that (re)loads later can ask for it.
  let last: Record<string, unknown> | null = null;
  let pending = '';
  let notes = '';
  const send = (payload: Record<string, unknown>) => {
    last = payload;
    // All windows: the app window shows the modal, the widget's dock a badge + menu item.
    for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed()) w.webContents.send('update:status', payload);
  };
  // GitHub release body (HTML) → plain lines for the update dialog.
  const notesOf = (info: { releaseNotes?: unknown }) => {
    const raw = info.releaseNotes;
    const html = typeof raw === 'string' ? raw
      : Array.isArray(raw) ? raw.map((n: any) => String(n?.note ?? '')).join('\n') : '';
    return html
      .replace(/<\/(li|p|div|h\d)>|<br\s*\/?>/gi, '\n')
      .replace(/<[^>]+>/g, '')
      .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&')
      .split('\n').map((l) => l.replace(/^\s*[-*•]\s*/, '').trim()).filter(Boolean)
      .slice(0, 8).join('\n');
  };

  autoUpdater.on('checking-for-update', () => { logUpdate('checking-for-update'); send({ state: 'checking' }); });
  autoUpdater.on('update-available', (info) => {
    logUpdate('update-available ' + info.version);
    pending = info.version; notes = notesOf(info);
    send({ state: 'available', version: pending, current: app.getVersion(), notes });
  });
  autoUpdater.on('update-not-available', () => { logUpdate('update-not-available'); send({ state: 'none' }); });
  autoUpdater.on('download-progress', (p) => send({
    state: 'downloading', version: pending, current: app.getVersion(), notes,
    percent: Math.floor(p.percent), transferred: p.transferred, total: p.total, bytesPerSecond: p.bytesPerSecond,
  }));
  autoUpdater.on('update-downloaded', (info) => {
    logUpdate('update-downloaded ' + info.version);
    send({ state: 'downloaded', version: info.version, current: app.getVersion(), notes: notes || notesOf(info) });
  });
  autoUpdater.on('error', (err) => { logUpdate('error ' + String(err?.message || err)); send({ state: 'error', message: String(err?.message || err), version: pending }); });

  // Renderer-initiated actions.
  ipcMain.handle('update:install', () => { logUpdate('install requested by user'); autoUpdater.quitAndInstall(); });
  ipcMain.handle('update:last', () => last);

  // Auto-update only makes sense for a packaged build pulling from GitHub Releases.
  if (!app.isPackaged) return;

  // First check once the page can receive status events (handlers above are already
  // registered, so the page may ask for the last status at any time).
  const check = () => autoUpdater.checkForUpdates().catch((e) => console.error('Update check failed:', e));
  win.webContents.once('did-finish-load', () => {
    check();
    setInterval(check, UPDATE_POLL_MS);
  });
}

async function createWindow() {
  try {
    // Start the express server
    const port = await startServer(app.getAppPath());

    // 설계 크기는 1200×800(1080p 125% 배율 화면의 작업 영역에도 들어감). 더 작은 화면에서는
    // 창과 화면 전체를 같은 비율로 줄여(zoomFactor) 레이아웃이 깨지지 않게 한다.
    const DESIGN = { width: 1200, height: 800 };
    const area = screen.getPrimaryDisplay().workAreaSize;
    const zoom = Math.min(1, (area.width - 24) / DESIGN.width, (area.height - 24) / DESIGN.height);

    // Frameless but NOT transparent: only then does Windows draw the native drop shadow, the 1px
    // border and (Windows 11) the rounded corners, like KS-Proof Reader / Explorer. A transparent
    // window gets none of them (measured 2026-12-14, Electron 42). Windows 10: shadow, square corners.
    const theme = savedTheme();
    nativeTheme.themeSource = theme;
    const win = new BrowserWindow({
      width: Math.round(DESIGN.width * zoom),
      height: Math.round(DESIGN.height * zoom),
      frame: false,
      transparent: false,
      backgroundColor: WINDOW_BG[theme],
      show: false, // shown on ready-to-show in app mode; in widget mode only as the dock's panel
      resizable: false,
      maximizable: false,
      fullscreenable: false,
      center: true,
      autoHideMenuBar: true,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        zoomFactor: zoom,
        // Keep running while hidden: in widget mode a folded panel's job must keep updating.
        backgroundThrottling: false,
        preload: path.join(__dirname, 'preload.cjs')
      }
    });

    appWindow = win;
    // Updater IPC first, then the page (the first check waits for did-finish-load).
    setupAutoUpdater(win);
    const url = `http://localhost:${port}`;
    const widget = setupWidget({
      main: win,
      url,
      preload: path.join(__dirname, 'preload.cjs'),
      appSize: { width: Math.round(DESIGN.width * zoom), height: Math.round(DESIGN.height * zoom) },
      appZoom: zoom,
      readSettings,
      writeSettings,
      broadcastSettings,
    });
    raiseApp = widget.raise;
    // Start in the mode the app was last closed in.
    widget.start(readSettings().mode === 'widget' ? 'widget' : 'app');
    // Chromium stores the zoom per host and restores it on load — a panel zoom from the widget (or an
    // earlier screen size) would come back on the next start. Set the app's zoom explicitly.
    win.webContents.once('did-finish-load', () => {
      if (widget.mode() === 'app') win.webContents.setZoomFactor(zoom);
    });
    // Make the PAGE exactly DESIGN×zoom: a frameless non-transparent window keeps invisible 8px resize
    // borders (left/right/bottom) inside its window bounds, so the constructor size gave a 1184×792 page
    // (measured; `useContentSize` and a pre-show setContentSize have no effect). setContentBounds is exact
    // once the window is ready, and only while it is resizable (see electron-widget.ts placeExact).
    win.once('ready-to-show', () => {
      const wa = screen.getPrimaryDisplay().workArea;
      const w = Math.round(DESIGN.width * zoom);
      const h = Math.round(DESIGN.height * zoom);
      win.setResizable(true);
      win.setContentBounds({ x: Math.round(wa.x + (wa.width - w) / 2), y: Math.round(wa.y + (wa.height - h) / 2), width: w, height: h });
      win.setResizable(false);
    });
    win.once('ready-to-show', () => {
      if (widget.mode() === 'app') win.show();
    });
    win.loadURL(url);
  } catch (error) {
    console.error("Failed to start server or create window:", error);
    // Never stay alive without a window: it would hold the single-instance lock and every later start
    // would quit silently.
    dialog.showErrorBox('KS-Utility', `앱을 시작하지 못했습니다.\n\n${(error as Error)?.message || error}`);
    app.quit();
  }
}

if (isFirstInstance) {
  app.on('second-instance', () => raiseApp?.());
  app.whenReady().then(createWindow);
} else {
  app.quit();
}

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
