// Ambient (global) types for the preload bridge and build-time defines.
// No imports/exports here on purpose: this file is a global script so every
// declaration below is visible everywhere without importing.

/** What an update is (sent with available / downloading / downloaded). */
interface UpdateInfo {
  version: string;
  /** The running version. */
  current: string;
  /** Release notes as plain lines (may be empty). */
  notes: string;
}

type UpdateStatus =
  | { state: "checking" }
  | { state: "none" }
  | ({ state: "available" } & UpdateInfo)
  | ({
      state: "downloading";
      percent: number;
      transferred: number;
      total: number;
      bytesPerSecond: number;
    } & UpdateInfo)
  | ({ state: "downloaded" } & UpdateInfo)
  | { state: "error"; message: string; version?: string };

/** Persistent user settings (userData/settings.json, owned by the main process). */
interface AppSettings {
  theme?: "dark" | "light";
  /** The mode the app was last in — it starts in it. */
  mode?: "app" | "widget";
  /** Mini widget config — read it through normalizeWidget (src/widget/shared.ts). */
  widget?: unknown;
}

/** Mini widget bridge (electron-widget.ts). States/config types live in src/widget/shared.ts. */
interface WidgetAPI {
  getState: () => Promise<{ mode: "app" | "widget"; panel: string | null }>;
  onState: (callback: (state: { mode: "app" | "widget"; panel: string | null }) => void) => () => void;
  enter: () => void;
  toApp: () => void;
  /** Open (or, if already open, fold) the panel for a module id or "settings". */
  open: (panel: string) => void;
  fold: () => void;
  /** The app window has painted the state it was sent — the main process shows it now. */
  rendered: () => void;
  configure: (patch: { pinned?: boolean; modules?: string[] }) => Promise<void>;
  resetPosition: () => Promise<void>;
  setBusy: (ids: string[]) => void;
  getBusy: () => Promise<string[]>;
  onBusy: (callback: (ids: string[]) => void) => () => void;
  /** Dock only: take the mouse (cursor over the bar/menu) or let it through to the windows below. */
  setInteractive: (on: boolean) => void;
  /** Dock only: the grip was pressed — the main process moves the dock with the cursor until dragEnd. */
  dragStart: () => void;
  dragEnd: () => void;
}

interface ElectronAPI {
  /** Absolute path of a dropped File (Electron webUtils). Empty string in a browser. */
  getPathForFile: (file: File) => string;
  /** The saved settings — synchronous so the theme is applied before the first paint. */
  getSettings?: () => AppSettings;
  /** Merge a patch into the saved settings. */
  setSettings?: (patch: Partial<AppSettings>) => Promise<void>;
  /** Settings changed (by any window); returns an unsubscribe function. */
  onSettingsChanged?: (callback: (settings: AppSettings) => void) => () => void;
  widget?: WidgetAPI;
  /** Subscribe to update status; returns an unsubscribe function. */
  onUpdateStatus: (callback: (status: UpdateStatus) => void) => () => void;
  /** Trigger an update check manually. */
  checkForUpdate: () => Promise<void>;
  /** The last status the main process sent (null before the first check). */
  getUpdateStatus?: () => Promise<UpdateStatus | null>;
  /** Quit and install a downloaded update. */
  installUpdate: () => Promise<void>;
}

interface Window {
  electronAPI?: ElectronAPI;
}

/** App version injected by Vite at build time (from package.json). */
declare const __APP_VERSION__: string;
