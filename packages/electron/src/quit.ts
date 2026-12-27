import { app } from 'electron';

/** The app quits after the end of `stop`: EL-9 of specs/electron.md. */
export function stopBeforeQuit(stop: () => Promise<unknown>): void {
  let state: 'waiting' | 'stopping' | 'stopped' = 'waiting';
  // `will-quit` comes after all windows are closed. At `before-quit`, a window can still refuse.
  app.on('will-quit', event => {
    if (state === 'stopped') return;
    event.preventDefault();
    if (state === 'stopping') return;
    state = 'stopping';
    stop().catch(console.error).finally(() => {
      state = 'stopped';
      app.quit();
    });
  });
}
