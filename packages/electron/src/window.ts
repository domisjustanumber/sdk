import type { BrowserWindow, BrowserWindowConstructorOptions } from 'electron';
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

/** A safe window: EL-10 to EL-13 of specs/electron.md. */
export function openWindow(options: WindowOptions): BrowserWindow {
  throw new Error('Not implemented');
}
