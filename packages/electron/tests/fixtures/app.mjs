// Small Electron apps for electron.test.mjs: `electron app.mjs -- <mode> <origin> <other origin>`.
// Each prints one line that starts with "result " and ends.
import { app, BrowserWindow, shell } from 'electron';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { Backend, openWindow, stopBeforeQuit } from '../../dist/index.js';

const [mode, origin, other] = process.argv.slice(-3);
const file = name => fileURLToPath(new URL(name, import.meta.url));
const tell = value => process.stdout.write(`result ${JSON.stringify(value)}\n`);
const loaded = window => new Promise(resolve => window.webContents.once('did-finish-load', resolve));
const inPage = (window, code) => window.webContents.executeJavaScript(code, true);
const hidden = { show: false };

async function links(page, ownLink) {
  const outside = [];
  shell.openExternal = async url => { outside.push(url); };
  const window = openWindow({ page, window: hidden });
  await loaded(window);
  const start = window.webContents.getURL();
  const trick = `${origin}@evil.example/`; // It starts with the origin and is another host.
  for (const address of [`${other}/link`, trick, 'freemocap-test:nothing', new URL('./other.html', import.meta.url).href]) {
    await inPage(window, `void (location.href = ${JSON.stringify(address)})`);
    await sleep(200);
  }
  for (const address of [`${other}/open`, 'freemocap-test:nothing']) {
    await inPage(window, `void window.open(${JSON.stringify(address)})`);
    await sleep(200);
  }
  const stayed = window.webContents.getURL() === start;
  const next = loaded(window);
  await inPage(window, `void (${ownLink})`);
  await next;
  tell({ outside, stayed, after: window.webContents.getURL().replace(/^file:.*\//, ''), windows: BrowserWindow.getAllWindows().length });
  app.exit();
}

const modes = {
  async filePage() {
    const window = openWindow({ page: 'page.html', hash: '/metrics?run=1', window: {
      ...hidden, title: 'Fixture', width: 640,
      webPreferences: { nodeIntegration: true, contextIsolation: false, sandbox: false, webSecurity: false },
    } });
    await loaded(window);
    const { nodeIntegration, contextIsolation, sandbox, webSecurity } = window.webContents.getLastWebPreferences();
    tell({
      width: window.getSize()[0], preferences: { nodeIntegration, contextIsolation, sandbox, webSecurity },
      ...await inPage(window, '({ title: document.title, hash: location.hash, node: typeof require + typeof process, bridge: typeof window.freemocapDesktop })'),
    });
    app.exit();
  },
  async httpPage() {
    const window = openWindow({ page: `${origin}/dev`, hash: 'part', window: hidden });
    await loaded(window);
    tell(window.webContents.getURL());
    app.exit();
  },
  async badPages() {
    const backend = new Backend('unused');
    tell([
      ...['file:///index.html', 'data:text/html,x', 'app://page/', 'missing.html'].map(page => ({ page })),
      { backend }, {}, { startScreen: 'page.html' }, { backend, startScreen: 'missing.html' }, { backend, startScreen: origin },
    ].map(options => {
      try { openWindow({ ...options, window: hidden }); return 'opened'; } catch (error) { return error.message; }
    }));
    app.exit();
  },
  async bridge() {
    // The first start fails, as in the EL-2 test; the page stays open for all of it.
    const backend = new Backend(process.env.FIXTURE_NODE, { args: [file('./backend.mjs'), 'second-time', process.env.FIXTURE_FLAG], onOutput() {} });
    const window = openWindow({ page: 'page.html', backend, window: hidden });
    await loaded(window);
    tell(await inPage(window, `(async () => {
      const desktop = window.freemocapDesktop, exits = [];
      const end = desktop.onBackendExit(exit => exits.push(exit));
      const failure = await desktop.startBackend().catch(error => error.message);
      const address = await desktop.startBackend();
      await desktop.stopBackend();
      end();
      await desktop.startBackend();
      await desktop.stopBackend();
      return { keys: Object.keys(desktop).sort(), failure, address, exits };
    })()`));
    window.destroy(); // The end of the window must not break the backend.
    await backend.start();
    await backend.stop();
    app.exit();
  },
  async ownPreload() {
    const backend = new Backend('unused');
    const window = openWindow({ page: 'page.html', backend, window: { ...hidden, webPreferences: { preload: file('./preload.cjs') } } });
    await loaded(window);
    tell(await inPage(window, '({ own: window.ownPreload, bridge: typeof window.freemocapDesktop })'));
    app.exit();
  },
  httpLinks: () => links(origin, 'location.href = "/second"'),
  fileLinks: () => links('page.html', 'location.reload()'),
  async startScreen() {
    const port = process.env.FIXTURE_PORT;
    const backend = new Backend(process.env.FIXTURE_NODE, { args: [file('./backend.mjs'), 'page', port], onOutput() {} });
    const window = openWindow({ backend, startScreen: 'page.html', hash: 'part', window: hidden });
    const seen = [];
    const see = async () => seen.push(await inPage(window, '({ title: document.title, hash: location.hash, bridge: typeof window.freemocapDesktop })'));
    const lastExit = () => inPage(window, 'window.freemocapDesktop.lastBackendExit()');
    await loaded(window);
    await see();
    const before = await lastExit() ?? null;

    let next = loaded(window);
    await inPage(window, 'void window.freemocapDesktop.startBackend()');
    await next;
    await see();
    next = loaded(window);
    await inPage(window, 'void (location.href = "/second")'); // EL-12: the links of the page that shows now count.
    await next;
    const second = window.webContents.getURL().replace(port, 'port');

    next = loaded(window);
    await fetch(`${backend.url}/die`).catch(() => {});
    await next;
    await see();
    const crash = await lastExit();

    next = loaded(window);
    await backend.start();
    await next;
    await see();
    const late = openWindow({ backend, startScreen: 'page.html', window: hidden }); // The backend is ready already.
    await loaded(late);
    const direct = late.webContents.getTitle();
    late.destroy();

    next = loaded(window);
    await backend.stop();
    await next;
    await see();
    tell({ seen, before, second, crash, direct });
    app.exit();
  },
  async failedStart() {
    // The first start fails. The start screen must stay as it is, because it shows the error.
    const backend = new Backend(process.env.FIXTURE_NODE, { args: [file('./backend.mjs'), 'early-exit'], onOutput() {} });
    const window = openWindow({ backend, startScreen: 'page.html', window: hidden });
    await loaded(window);
    await inPage(window, 'window.freemocapDesktop.startBackend().catch(error => { document.title = error.message.includes("port is broken") ? "error shown" : error.message; })');
    await sleep(500);
    tell(await inPage(window, 'document.title'));
    app.exit();
  },
  async devServer() {
    // In development the page comes from Vite, and only while the backend is ready.
    const backend = new Backend(process.env.FIXTURE_NODE, { args: [file('./backend.mjs'), 'page', '0'], onOutput() {} });
    const window = openWindow({ page: `${origin}/dev`, backend, startScreen: 'page.html', window: hidden });
    await loaded(window);
    const first = window.webContents.getTitle();
    const next = loaded(window);
    await backend.start();
    await next;
    tell({ first, then: window.webContents.getURL(), bridge: await inPage(window, 'typeof window.freemocapDesktop') });
    await backend.stop();
    app.exit();
  },
  async popup() {
    // A page that opens a second page with `window.open`, as in any browser.
    const outside = [];
    shell.openExternal = async url => { outside.push(url); };
    const window = openWindow({ page: origin, window: hidden });
    await loaded(window);
    const created = new Promise(resolve => app.once('browser-window-created', (_, child) => { child.hide(); resolve(child); }));
    await inPage(window, 'void window.open("/metrics", "", "nodeIntegration=yes,contextIsolation=no")');
    const child = await created;
    await loaded(child);
    const { nodeIntegration, contextIsolation, sandbox, webSecurity } = child.webContents.getLastWebPreferences();
    await inPage(child, `void (location.href = ${JSON.stringify(`${other}/link`)})`);
    await sleep(200);
    tell({ url: child.webContents.getURL(), preferences: { nodeIntegration, contextIsolation, sandbox, webSecurity }, outside });
    app.exit();
  },
  async quit() {
    // Two backends and two windows; the second window refuses the first close, as an editor with unsaved work.
    const events = [];
    const stop = (name, ms) => async () => { events.push(`${name} stops`); await sleep(ms); events.push(`${name} stopped`); };
    stopBeforeQuit(stop('fast', 50));
    stopBeforeQuit(stop('slow', 400));
    app.on('quit', () => tell(events));
    const windows = ['page.html', 'other.html'].map(page => openWindow({ page, window: hidden }));
    await Promise.all(windows.map(loaded));
    windows[1].once('close', event => { event.preventDefault(); events.push('close refused'); });
    app.quit();
    await sleep(300);
    events.push('still open');
    windows[1].close();
    if (!windows[0].isDestroyed()) windows[0].close();
  },
};

// Not `await`: Electron is ready only after the end of this module.
app.whenReady().then(modes[mode]).catch(error => { console.error(error); app.exit(1); });
