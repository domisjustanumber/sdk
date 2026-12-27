/** `window.freemocapDesktop`: EL-13 of specs/electron.md. CommonJS, because a sandboxed preload cannot be a module. */
import electron = require('electron');
import type { BackendExit } from './backend.js' with { 'resolution-mode': 'import' };
import type { DesktopBridge } from './window.js' with { 'resolution-mode': 'import' };

declare const location: { protocol: string };
const { contextBridge, ipcRenderer } = electron;

const bridge: DesktopBridge = {
  startBackend: () => ipcRenderer.invoke('freemocap:start-backend'),
  stopBackend: () => ipcRenderer.invoke('freemocap:stop-backend'),
  lastBackendExit: () => ipcRenderer.invoke('freemocap:last-backend-exit'),
  onBackendExit: listener => {
    const tell = (_: unknown, exit: BackendExit) => listener(exit);
    ipcRenderer.on('freemocap:backend-exit', tell);
    return () => { ipcRenderer.off('freemocap:backend-exit', tell); };
  },
};

// A window with a start screen also shows the page of the backend, and this script runs there too.
if (location.protocol === 'file:' || !process.argv.includes('--freemocap-start-screen')) {
  contextBridge.exposeInMainWorld('freemocapDesktop', bridge);
}
