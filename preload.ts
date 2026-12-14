import { contextBridge, webUtils, ipcRenderer } from 'electron';

contextBridge.exposeInMainWorld('electronAPI', {
  getPathForFile: (file: any) => {
    try {
      return webUtils.getPathForFile(file);
    } catch (e) {
      return "";
    }
  },

  // --- Saved settings (theme, …) — userData/settings.json in the main process.
  // Synchronous read so the renderer can set the theme before its first paint.
  getSettings: () => {
    try {
      return ipcRenderer.sendSync('settings:get') || {};
    } catch (e) {
      return {};
    }
  },
  setSettings: (patch: Record<string, unknown>) => ipcRenderer.invoke('settings:set', patch),

  // --- Auto-update bridge ---------------------------------------------------
  // Subscribe to update status pushes from the main process. Returns an
  // unsubscribe function so React effects can clean up.
  onUpdateStatus: (callback: (status: any) => void) => {
    const listener = (_event: unknown, status: any) => callback(status);
    ipcRenderer.on('update:status', listener);
    return () => ipcRenderer.removeListener('update:status', listener);
  },
  // Manually trigger an update check (also runs automatically on launch).
  checkForUpdate: () => ipcRenderer.invoke('update:check'),
  // The most recent status (for a page that subscribed after it was sent).
  getUpdateStatus: () => ipcRenderer.invoke('update:last'),
  // Quit and install a downloaded update immediately.
  installUpdate: () => ipcRenderer.invoke('update:install'),
});
