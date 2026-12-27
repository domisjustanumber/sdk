// The windows and the end of the app: EL-9 to EL-13 of specs/electron.md, in the real Electron.
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const electron = createRequire(import.meta.url)('electron');
const appFile = fileURLToPath(new URL('./fixtures/app.mjs', import.meta.url));
const servers = [];
let origin, other, profiles, port;

before(async () => {
  profiles = mkdtempSync(join(tmpdir(), 'freemocap-electron-'));
  [origin, other] = await Promise.all([1, 2].map(() => new Promise(resolve => {
    const server = createServer((_, response) => response.setHeader('content-type', 'text/html').end('<title>Page</title>'));
    servers.push(server);
    server.listen(0, '127.0.0.1', () => resolve(`http://127.0.0.1:${server.address().port}`));
  })));
  const probe = createServer();
  port = await new Promise(resolve => { probe.listen(0, '127.0.0.1', () => { const free = probe.address().port; probe.close(() => resolve(free)); }); });
});
after(() => {
  for (const server of servers) { server.closeAllConnections(); server.close(); }
  rmSync(profiles, { recursive: true, force: true, maxRetries: 5 });
});

/** The result of one mode of fixtures/app.mjs. */
const run = mode => new Promise((resolve, reject) => {
  // Without `--`, Electron on Windows ends at once when more arguments follow a URL.
  execFile(electron, [`--user-data-dir=${join(profiles, mode)}`, appFile, '--', mode, origin, other], {
    timeout: 15_000, env: { ...process.env, FIXTURE_NODE: process.execPath, FIXTURE_FLAG: join(profiles, 'flag.txt'), FIXTURE_PORT: String(port) },
  }, (error, stdout, stderr) => {
    const line = stdout.split('\n').find(text => text.startsWith('result '));
    if (error || !line) reject(new Error(`${mode}: ${error?.message ?? 'no result'}\n${stdout}\n${stderr}`));
    else resolve(JSON.parse(line.slice('result '.length)));
  });
});

// One Electron for each test, at the same time.
test('Electron', { concurrency: true }, async t => {
  await Promise.all([
    t.test('EL-10 EL-11 a page from the files of the app, in a safe window', async () => {
      assert.deepEqual(await run('filePage'), {
        title: 'File page', hash: '#/metrics?run=1',
        width: 640, // The options of the app are kept, except the safe ones.
        preferences: { nodeIntegration: false, contextIsolation: true, sandbox: true, webSecurity: true },
        node: 'undefinedundefined',
        bridge: 'undefined', // EL-13: a window without a backend gets nothing.
      });
    }),
    t.test('EL-10 a page from a server', async () => {
      assert.equal(await run('httpPage'), `${origin}/dev#part`);
    }),
    t.test('EL-10 any other page is an error', async () => {
      for (const message of await run('badPages')) assert.match(message, /page|start screen/i);
    }),
    t.test('EL-12 links of a page from a server', async () => {
      assert.deepEqual(await run('httpLinks'), {
        outside: [`${other}/link`, `${origin}@evil.example/`, `${other}/open`], stayed: true, after: `${origin}/second`, windows: 1,
      });
    }),
    t.test('EL-12 links of a page from a file', async () => {
      assert.deepEqual(await run('fileLinks'), {
        outside: [`${other}/link`, `${origin}@evil.example/`, `${other}/open`], stayed: true, after: 'page.html', windows: 1,
      });
    }),
    t.test('EL-10 EL-12 EL-13 the start screen shows while the backend is not ready, its page while it is', async () => {
      const start = { title: 'File page', hash: '', bridge: 'object' };
      const page = { title: 'Backend page', hash: '#part', bridge: 'undefined' }; // A page of a server gets nothing.
      assert.deepEqual(await run('startScreen'), {
        seen: [start, page, start, page, start], before: null, second: 'http://127.0.0.1:port/second',
        crash: { code: 3, signal: null, requested: false }, direct: 'Backend page',
      });
    }),
    t.test('EL-10 a failed start leaves the start screen with its error', async () => {
      assert.equal(await run('failedStart'), 'error shown');
    }),
    t.test('EL-10 in development the page comes from its own address', async () => {
      assert.deepEqual(await run('devServer'), { first: 'File page', then: `${origin}/dev`, bridge: 'undefined' });
    }),
    t.test('EL-12 a page opens a second safe window of its server with window.open', async () => {
      assert.deepEqual(await run('popup'), {
        url: `${origin}/metrics`, outside: [`${other}/link`],
        preferences: { nodeIntegration: false, contextIsolation: true, sandbox: true, webSecurity: true },
      });
    }),
    t.test('EL-13 the page starts and stops the backend, also after a failed start', async () => {
      const result = await run('bridge');
      assert.deepEqual(result.keys, ['lastBackendExit', 'onBackendExit', 'startBackend', 'stopBackend'], 'nothing else reaches the page');
      assert.match(result.failure, /\b2\b/);
      assert.equal(result.address, 'http://127.0.0.1:9876');
      assert.deepEqual(result.exits, [{ code: 2, signal: null, requested: false }, { code: 0, signal: null, requested: true }]);
    }),
    t.test('EL-13 the preload of the app replaces the preload of the package', async () => {
      assert.deepEqual(await run('ownPreload'), { own: true, bridge: 'undefined' });
    }),
    t.test('EL-9 the quit waits for each backend, and a refused close stops none', async () => {
      assert.deepEqual(await run('quit'), ['close refused', 'still open', 'fast stops', 'slow stops', 'fast stopped', 'slow stopped']);
    }),
  ]);
});
