# @freemocap/electron

The desktop side of an app on the FreeMoCap SDK. It starts and stops the packaged Python backend, and shows its page in a safe Electron window.
The page comes from the backend and needs nothing from Electron, so it also works in a normal browser.
The rules are in [specs/electron.md](../../specs/electron.md). [example/](example/) is the smallest complete app: copy it to start a new one.

## Main process

```js
import { app } from 'electron';
import { Backend, openWindow, packagedBackend, stopBeforeQuit } from '@freemocap/electron';

const backend = new Backend(packagedBackend('my_server'));
stopBeforeQuit(() => backend.stop());
app.whenReady().then(() => {
  openWindow({ backend, startScreen: 'start.html', page: process.env.VITE_DEV_SERVER_URL, window: { title: 'My app' } });
});
```

- **Start screen:** a small file of the app. It calls `window.freemocapDesktop.startBackend()`, and shows the reason when the backend fails, stops or crashes.
- **An app that saves recordings at its end:** `backend.stop({ timeoutMs: Infinity })` never kills the backend.
- **An app with an updater:** call `backend.stop()` before `quitAndInstall()`.
- **A page in the files of the app**, as in FreeMoCap: `openWindow({ page: 'dist/index.html', backend })`. That page gets `window.freemocapDesktop` too.
- **If you bundle the main process:** put `@freemocap/electron/preload` beside it as `preload.cjs`. The example shows how with Vite.

## Python entry point

```python
app = create_app(title="My app", version=sys.argv[1], routers=[router], ui_folder=Path(__file__).parent / "ui")
run_desktop_server(app, port=17853)
```

Choose your own port number and keep it: a browser keeps the settings of a page for each address with its port.
A second copy of the same title and version uses the server that runs already, so give each release its own version.

## Try the example

```text
cd packages/server          then: uv sync --frozen --group dev --extra bundle
cd packages/electron        then: npm ci && npm run build
cd example                  then: npx vite            (development)
                                  npm run dist        (installer, in example/dist)
```

## Tests

`npm test` starts real backends and the real Electron; the environment of `packages/server` must exist.
`npm run test:packaged` tests the built example on Windows, after `npm run dist` in `example/`.
Tested on Windows only. macOS, Linux, signing and updates are not tested.
