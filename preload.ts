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
  // Settings changed in another window (theme from the app, widget config from the settings panel).
  onSettingsChanged: (callback: (settings: any) => void) => {
    const listener = (_event: unknown, s: any) => callback(s);
    ipcRenderer.on('settings:changed', listener);
    return () => ipcRenderer.removeListener('settings:changed', listener);
  },

  // --- Mini widget (electron-widget.ts) --------------------------------------
  widget: {
    getState: () => ipcRenderer.invoke('widget:get-state'),
    onState: (callback: (state: any) => void) => {
      const listener = (_event: unknown, s: any) => callback(s);
      ipcRenderer.on('widget:state', listener);
      return () => ipcRenderer.removeListener('widget:state', listener);
    },
    enter: () => ipcRenderer.send('widget:enter'),
    toApp: () => ipcRenderer.send('widget:to-app'),
    open: (panel: string) => ipcRenderer.send('widget:open', panel),
    fold: () => ipcRenderer.send('widget:fold'),
    rendered: () => ipcRenderer.send('widget:rendered'),
    configure: (patch: Record<string, unknown>) => ipcRenderer.invoke('widget:configure', patch),
    resetPosition: () => ipcRenderer.invoke('widget:reset-position'),
    setBusy: (ids: string[]) => ipcRenderer.send('widget:busy', ids),
    getBusy: () => ipcRenderer.invoke('widget:get-busy'),
    onBusy: (callback: (ids: string[]) => void) => {
      const listener = (_event: unknown, ids: string[]) => callback(ids);
      ipcRenderer.on('widget:busy', listener);
      return () => ipcRenderer.removeListener('widget:busy', listener);
    },
    setInteractive: (on: boolean) => ipcRenderer.send('dock:interactive', on),
    dragStart: () => ipcRenderer.send('dock:drag-start'),
    dragEnd: () => ipcRenderer.send('dock:drag-end'),
  },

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
