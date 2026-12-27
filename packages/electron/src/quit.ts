/** The app quits after the end of `stop`: EL-9 of specs/electron.md. */
export function stopBeforeQuit(stop: () => Promise<unknown>): void {
  throw new Error('Not implemented');
}
