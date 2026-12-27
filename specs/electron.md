# Desktop apps on Electron

Status: **approved by the owner on 2026-12-27.**

`@freemocap/electron`, in `packages/electron`, is the Electron counterpart of the Rust crate in `packages/desktop`.
The goal is a server that works with any web browser. Electron is the browser that comes with the app, so its version is known.
Thus the page comes from the server, and Electron has two jobs: start and stop the server (the "backend"), and show its page in a safe window.
The rest follows the Electron setup of FreeMoCap (`freemocap-ui/electron`, branch `development`).

## The whole main process of an app

```js
import { app } from 'electron';
import { Backend, openWindow, packagedBackend, stopBeforeQuit } from '@freemocap/electron';

const backend = new Backend(packagedBackend('my_server'));
stopBeforeQuit(() => backend.stop());
app.whenReady().then(() => {
  openWindow({ backend, startScreen: 'start.html', page: process.env.VITE_DEV_SERVER_URL, window: { title: 'My app' } });
});
```

`start.html` calls `window.freemocapDesktop.startBackend()`. When the backend is ready, the window goes to its page.

The Python side:

```python
app = create_app(title="My app", version="1.2.0", routers=[router], ui_folder=Path(__file__).parent / "ui")
run_desktop_server(app, port=17853)
```

`python -m freemocap_sdk.bundle --add-data <built page>:ui` puts the built page into the backend. This option exists already.

## What stays as in FreeMoCap, and what changes

The same: the window opens at once, the window is isolated, the backend sits in `app.asar.unpacked`, a preferred port, the kinds of installer, and development with Vite.

| | FreeMoCap | This package | Reason |
| --- | --- | --- | --- |
| Page | from the files of the app | from the backend (EL-10) | the same page works in each browser |
| Start of the backend | from the page | from a start screen (EL-10) | a page of the backend cannot start it |
| Close of the app | kills the backend at once | asks first (EL-4) | the backend closes cameras and GPU sessions and ends its saves |
| Crash of the app | nothing tells the backend | the backend stops cleanly (EL-7) | the same |
| Start | `exec` | `spawn` (EL-3) | Node ends an `exec` process after a set amount of output |
| Same app runs already | starts a second backend | uses the one that runs (EL-18) | two backends cannot share the cameras |
| Ready line | `FREEMOCAP_PORT=` | `freemocap_ready` (EL-1) | `run_desktop_server` has it already |

FreeMoCap can move in steps: `openWindow({ page: 'dist/index.html', backend })` keeps its page in the files of the app and gives it the bridge of EL-13.

## The backend

`new Backend(executable, options)` starts nothing yet. The options are `args`, `env`, `readyTimeoutMs`, `stopTimeoutMs` and `onOutput`.
`backend.url` is the address while the backend is ready, and `backend.lastExit` is its last end. The event `ready` gives the address.

- **EL-1 Start.** `start()` gives the address from the ready line, for example `http://127.0.0.1:50123`. Only an `http` address of this computer with a port is accepted.
  A backend that starts or runs is not started again: the call gives the same address. Arguments and `env` reach it as they are, with any special characters.
- **EL-2 Failed start.** `start()` fails when the program is missing, ends first, gives a bad address, or is not ready in time (30 seconds).
  The error has the exit code or the signal, and the last output. No process stays, and the next `start()` is a fresh one.
- **EL-3 Output.** The app reads all output at all times, with no limit. Each line goes to `onOutput`, for a log file; the default is stderr.
- **EL-4 Stop.** `stop()` sends the shutdown command, closes stdin and waits for the end. After 10 seconds it kills the backend and the processes that it started.
  `stop({ timeoutMs })` sets another time for this stop, for example when cameras need longer. More calls share one stop, and the first one sets the time.
- **EL-5 Never kill.** With `timeoutMs: Infinity` the stop waits without a limit. An app that saves recordings at its end needs this.
- **EL-6 End.** The event `exit` gives `{ code, signal, requested }`. `requested` is false when the backend ended by itself.
- **EL-7 Crash of the app.** The system closes stdin, and `run_desktop_server` stops cleanly by itself. A backend that hangs at this moment stays: no process is left to kill it.
  On Windows, Node kills its direct child when the app dies, before the child can clean up (measured with Node 26 on 2026-12-27).
  So on Windows the package starts the backend through a hidden `cmd.exe`: that one is killed, and the backend stops cleanly. Node's `detached` option also works, but then helper processes open visible console windows.
- **EL-8 Restart.** A `start()` during a stop waits for the end of the old process, so two backends never run together. The last call wins: a `stop()` cancels a `start()` that still waits.

The Rust crate compares the process ID in the ready line; this package does not. The line comes through a pipe that only our own process has, and EL-4 kills the whole tree.
So an app in development can start `python desktop_entry.py` from a virtual environment, where Windows puts a second process in between.

## The end of the app

- **EL-9 Quit.** `stopBeforeQuit(stop)` holds the quit until `stop` is done. It acts after all windows are closed: a window that refuses to close, for example an editor with unsaved work, keeps its backend.
  With more than one backend, call it once for each.
- Windows sends no such event at a sign-out or a shutdown of the computer [@electronApp2026]. EL-7 covers this.
- An app with an updater stops the backend before `quitAndInstall()`. That call starts the installer first and quits after it, and the installer cannot replace files that are in use.

## The port, and a server that runs already

These two rules are in `run_desktop_server(app, port=...)`, so Tauri apps get them too. `port=0`, the default, stays as it is: any free port, always an own server.

- **EL-17 Port.** With a `port`, the server takes that one, or else the next free one of the 50 from there, or else any free one. A restart gets the same port again.
  A browser keeps the settings of a page for each address with its port, so a new port at each start would lose them. Each app chooses its own number.
- **EL-18 The same app runs already.** When the server on a taken port has the same title and version, no second server starts. The ready line gives the address of the one that runs.
  The stop of this app leaves that server as it is. When that server ends, the program that used it ends too, with an error code, and the start screen shows.
  Title and version come from `/openapi.json`, which each `create_app` has. `create_app` gets `version` for this.
  A server of another app or version, or one that does not answer in 2 seconds, counts as a taken port (EL-17).

## The windows

`openWindow({ backend, startScreen, page, hash, window })` returns Electron's `BrowserWindow`. `window` takes the normal options of Electron: title, icon, size, parent.
An app can open more windows, with another `hash` or `page`.

- **EL-10 Page.** With `startScreen`, a file of the app, the window shows the page of the backend while the backend is ready, and the start screen at all other times: before the start, after a stop, after a crash.
  A failed start leaves the start screen as it is, with its error. The start screen gives the reason and a start button. An app can put start and stop in its menu too.
  `page` replaces the page of the backend, for example with the address of Vite in development. Without `startScreen`, the window always shows `page`.
  `page` is a file of the app or an `http` address. Anything else is an error. The package adds no protocol of its own, also not for video.
- **EL-11 Safe.** Context isolation, the sandbox and web security are always on, and Node is off in the page. `window` cannot change these four.
- **EL-12 Links.** A page cannot leave its file or its server. A link to another `http` or `https` address opens in the user's browser. All else is refused.
  `window.open` to an address of the same server opens a second window with the same rules. So a page opens its extra windows as in any browser.
- **EL-13 Bridge.** The start screen gets `window.freemocapDesktop` with `startBackend()`, `stopBackend()`, `lastBackendExit()` and `onBackendExit(listener)`, and nothing else.
  The page of the backend gets nothing, so it works the same in each browser. In a window with `backend` and no `startScreen`, the page gets the bridge.
  An app with more needs gives its own `webPreferences.preload`, and can bundle `@freemocap/electron/preload` into it. Its page must also work without it.

## The installer

The app uses `electron-builder` with its own configuration. The example is the pattern to copy; it has FreeMoCap's settings, with `npmRebuild: false`.

- **EL-14 Place of the backend.** The folder of `freemocap_sdk.bundle` goes into the app and is unpacked: `app.asar.unpacked/<name>/`. `packagedBackend(name)` gives the path of the program in it, with `.exe` on Windows.
- **EL-15 Targets.** Windows: NSIS for one user, and ZIP. macOS: DMG and ZIP. Linux: AppImage and DEB.
  Each is built on its own system, because PyInstaller cannot build for another one [@pyinstallerModes2026].
- **EL-16 Packaged app.** The packaged example starts, shows the page of its backend, and the page reaches the backend over HTTP and WebSocket. After a normal close and after a crash of the app, no process stays.

## What the app supplies

Name, version, port, start screen, icon, menus, one instance or more, file dialogs, error texts, Python routes, pages, updater, signing and its accounts, permissions of macOS, publishing.

## What "default" means

- `README.md`, `PACKAGES.md` and `AGENTS.md` put Electron first, for a new app. Tauri follows as an option with its own package. The text of `bundle.py` names both.
- The one example app, `packages/electron/example/`, runs on Electron: `npm run dev` in development, where Vite passes the requests on to the backend, so the page has one address there too; `npm run dist` for the installer.
- `packages/desktop` and its tests do not change.

## New npm packages

All are development packages. An app installs its own Electron, so the package names it as a peer dependency (`electron >=45`).

| Package | Version | FreeMoCap `development` | For |
| --- | --- | --- | --- |
| `electron` | 45.8.2 | 35.7.5 | the tests and the example |
| `electron-builder` | 26.18.0 | 26.8.1 | the installer of the example |
| `vite` | 8.4.6 | 7.3.1 | the example |
| `vite-plugin-electron` | 1.2.0 | 0.28.8 | the example |
| `typescript` | 7.1.2 | 6.0.2 | the build |
| `@types/node` | 22.x | 22.x | the build |

Electron downloads its program at the first start, not at `npm install`.

## Tested where

Planned: Windows only, with a packaged build. macOS, Linux, signing and updates will not be tested.

## Not in this spec

- The code of APP-1 and APP-2 (`specs/app-server.md`) comes first: the backend cannot serve its page without it.
- The refusal of WebSockets from other websites has its own task.
- A server on another computer needs its own spec: a login, and `https` or a page from this computer, because the engine gives its video decoders only to those.
