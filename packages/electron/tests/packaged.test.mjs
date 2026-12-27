// The packaged example app: EL-14 and EL-16 of specs/electron.md. Windows only, after `npm run dist` in example/.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const program = fileURLToPath(new URL('../example/dist/win-unpacked/FreeMoCap SDK example.exe', import.meta.url));
const skip = process.platform !== 'win32' && 'only the Windows build is tested';

const freePort = () => new Promise(resolve => {
  const server = createServer().listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => resolve(port)); });
});

/** The names of the running programs from the folder of the app: the app itself and its backend. */
const running = () => execFileSync('powershell', ['-NoProfile', '-Command',
  '(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($env:APP_FOLDER) }).Name'],
{ encoding: 'utf8', env: { ...process.env, APP_FOLDER: dirname(program) } }).split(/\r?\n/).filter(Boolean);

async function until(condition, message) {
  for (const end = Date.now() + 40_000; Date.now() < end; await sleep(250)) {
    const value = await condition();
    if (value) return value;
  }
  assert.fail(message);
}

for (const [name, taskkill] of [['a normal close', []], ['a crash of the app', ['/F']]]) {
  test(`EL-16 the page reaches the backend, and nothing stays after ${name}`, { skip }, async t => {
    assert.ok(existsSync(program), 'Build the example first: npm run dist in packages/electron/example');
    assert.deepEqual(running(), [], 'the example runs already');
    const profile = mkdtempSync(join(tmpdir(), 'freemocap-electron-'));
    const port = await freePort();
    const app = spawn(program, [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`], { stdio: 'ignore' });
    t.after(async () => {
      if (app.exitCode === null && app.signalCode === null) execFileSync('taskkill', ['/PID', String(app.pid), '/T', '/F']);
      await sleep(500);
      rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
    });
    // The page writes its state into its title, and Chromium lists the titles of its pages.
    await until(async () => {
      const pages = await fetch(`http://127.0.0.1:${port}/json/list`).then(response => response.json(), () => []);
      return pages.some(page => page.title === 'HTTP and WebSocket connected' && page.url.startsWith('http://127.0.0.1:'));
    }, 'the page did not reach the backend');
    assert.ok(running().includes('example-backend'), 'the backend runs from the folder of the app');
    execFileSync('taskkill', ['/PID', String(app.pid), ...taskkill]);
    // First its `exit` event: the clean-up above must not kill an app that has ended.
    await until(() => app.exitCode !== null || app.signalCode !== null, 'the app is still there');
    await until(() => running().length === 0, `still running: ${running()}`);
  });
}
