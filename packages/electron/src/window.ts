import { app, BrowserWindow, shell, type BrowserWindowConstructorOptions, type WebPreferences } from 'electron';
import { existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import type { Backend, BackendExit } from './backend.js';

export interface WindowOptions {
  /** A file of the app, or an `http` address. Default: the page of the backend. */
  page?: string;
  /** A file of the app. The window shows it while the backend is not ready. */
  startScreen?: string;
  backend?: Backend;
  /** The part of the address of `page` after `#`. */
  hash?: string;
  window?: BrowserWindowConstructorOptions;
}

/** `window.freemocapDesktop` in a page of the app: EL-13 of specs/electron.md. */
export interface DesktopBridge {
  startBackend(): Promise<string>;
  stopBackend(): Promise<void>;
  /** `undefined`: no backend ended since the start of the app. */
  lastBackendExit(): Promise<BackendExit | undefined>;
  /** It returns the function that ends the listening. */
  onBackendExit(listener: (exit: BackendExit) => void): () => void;
}

const SAFE: WebPreferences = { contextIsolation: true, sandbox: true, webSecurity: true, nodeIntegration: false };

/** A safe window: EL-10 to EL-13 of specs/electron.md. */
export function openWindow({ page, startScreen, backend, hash = '', window: options = {} }: WindowOptions): BrowserWindow {
  if (startScreen !== undefined && !backend) throw new Error('A start screen needs a backend');
  if (startScreen === undefined && page === undefined) throw new Error('A window needs a page or a start screen');
  const startUrl = startScreen === undefined ? undefined : fileUrl(startScreen);
  const pageUrl = page === undefined ? undefined : /^https?:\/\//i.test(page) ? page : fileUrl(page);

  const window = new BrowserWindow({
    ...options,
    webPreferences: {
      // Not `new URL('./preload.cjs', import.meta.url)`: Vite puts such a file into the bundle of the app as data.
      ...backend && { preload: join(import.meta.dirname, 'preload.cjs') },
      ...options.webPreferences,
      additionalArguments: [...options.webPreferences?.additionalArguments ?? [], ...startUrl ? ['--freemocap-start-screen'] : []],
      ...SAFE,
    },
  });
  guardLinks(window);

  let shown: string | undefined;
  const show = () => {
    const target = startUrl && !backend?.url ? startUrl : withHash(pageUrl ?? backend!.url!, hash);
    // After a failed start, the start screen shows already, with the error.
    if (target === shown) return;
    shown = target;
    window.loadURL(target).catch(error => { if (error.code !== 'ERR_ABORTED') console.error(error); });
  };
  show();

  if (backend) {
    const { ipc } = window.webContents;
    ipc.handle('freemocap:start-backend', () => backend.start());
    ipc.handle('freemocap:stop-backend', () => backend.stop());
    ipc.handle('freemocap:last-backend-exit', () => backend.lastExit);
    const onExit = (exit: BackendExit) => {
      window.webContents.send('freemocap:backend-exit', exit);
      show();
    };
    backend.on('ready', show);
    backend.on('exit', onExit);
    window.once('closed', () => {
      backend.off('ready', show);
      backend.off('exit', onExit);
    });
  }
  return window;
}

function fileUrl(path: string): string {
  const url = pathToFileURL(resolve(app.getAppPath(), path));
  if (!existsSync(url)) throw new Error(`The page is not an HTTP address or a file of the app: ${path}`);
  return url.href;
}

function withHash(address: string, hash: string): string {
  const url = new URL(address);
  if (hash) url.hash = hash;
  return url.href;
}

/** `opener` is the page that opened the window: a new window has no address yet when its first page loads. */
function guardLinks(window: BrowserWindow, opener = 'about:blank'): void {
  const { webContents } = window;
  const current = () => new URL(webContents.getURL() || opener);
  // The origin of each file is the text "null".
  const isSameServer = (target: URL) => target.origin !== 'null' && target.origin === current().origin;
  const isSameFile = (target: URL) => target.protocol === 'file:' && target.href.split(/[?#]/)[0] === current().href.split(/[?#]/)[0];
  const openInBrowser = (target: URL) => { if (/^https?:$/.test(target.protocol)) shell.openExternal(target.href).catch(console.error); };

  webContents.on('will-navigate', event => {
    const target = new URL(event.url);
    if (isSameServer(target) || isSameFile(target)) return;
    event.preventDefault();
    openInBrowser(target);
  });
  webContents.setWindowOpenHandler(({ url }) => {
    const target = URL.canParse(url) ? new URL(url) : undefined;
    if (target && isSameServer(target)) return { action: 'allow', overrideBrowserWindowOptions: { webPreferences: SAFE } };
    if (target) openInBrowser(target);
    return { action: 'deny' };
  });
  webContents.on('did-create-window', child => guardLinks(child, webContents.getURL()));
}
