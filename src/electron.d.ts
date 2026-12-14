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
}

interface ElectronAPI {
  /** Absolute path of a dropped File (Electron webUtils). Empty string in a browser. */
  getPathForFile: (file: File) => string;
  /** The saved settings — synchronous so the theme is applied before the first paint. */
  getSettings?: () => AppSettings;
  /** Merge a patch into the saved settings. */
  setSettings?: (patch: Partial<AppSettings>) => Promise<void>;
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
