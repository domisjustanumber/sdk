// The backend process: EL-1 to EL-8 and EL-14 of specs/electron.md.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { connect } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { test } from 'node:test';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { Backend, packagedBackend } from '../dist/backend.js';

const file = path => fileURLToPath(new URL(path, import.meta.url));
const windows = process.platform === 'win32';
// The environment of packages/server (`uv sync --group dev`), or another Python that has freemocap-sdk-server.
const python = process.env.FREEMOCAP_SDK_PYTHON ?? file(`../../server/.venv/${windows ? 'Scripts/python.exe' : 'bin/python'}`);
const pythonFixture = file('../../server/tests/desktop_fixture.py');

/** A Node backend of fixtures/backend.mjs, with its lines, its ends, and the process IDs that it told. */
function make(mode, { argument = '', ...options } = {}) {
  const lines = [], exits = [];
  const backend = new Backend(process.execPath, {
    args: [file('./fixtures/backend.mjs'), mode, argument], onOutput: line => lines.push(line), ...options,
  });
  backend.on('exit', exit => exits.push(exit));
  return { backend, lines, exits, pid: name => Number(lines.findLast(line => line.startsWith(`${name} `))?.split(' ')[1]) };
}
const requested = code => ({ code, signal: null, requested: true });

function alive(pid) {
  assert.ok(pid > 0, 'the fixture told its process ID');
  try { process.kill(pid, 0); return true; } catch { return false; }
}

async function until(condition, message) {
  for (const end = Date.now() + 10_000; Date.now() < end; await sleep(50)) if (await condition()) return;
  assert.fail(message);
}

const portIsOpen = url => new Promise(resolve => {
  const socket = connect(Number(new URL(url).port), '127.0.0.1', () => { socket.destroy(); resolve(true); });
  socket.on('error', () => resolve(false));
});

function markerFile(t) {
  const folder = mkdtempSync(join(tmpdir(), 'freemocap-electron-'));
  t.after(() => rmSync(folder, { recursive: true, force: true }));
  return join(folder, 'marker.txt');
}

test('EL-1 EL-4 the real Python backend: ready, HTTP, WebSocket, stop', async t => {
  assert.ok(existsSync(python), `No Python at ${python}: run "uv sync --group dev" in packages/server`);
  const marker = markerFile(t);
  const backend = new Backend(python, { args: [pythonFixture, marker] });
  t.after(() => backend.stop());
  const exit = once(backend, 'exit');
  const ready = once(backend, 'ready');
  assert.equal(backend.url, undefined);
  const url = await backend.start();
  assert.deepEqual(await ready, [url]);
  assert.equal(backend.url, url);
  assert.equal(backend.lastExit, undefined);
  assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
  assert.deepEqual(await (await fetch(`${url}/status`)).json(), { ready: true });

  const socket = new WebSocket(`${url.replace('http', 'ws')}/websocket/connect`);
  const answer = new Promise((resolve, reject) => { socket.onmessage = event => resolve(event.data); socket.onerror = reject; });
  socket.onopen = () => socket.send('ping');
  assert.equal(await answer, 'pong');
  socket.close();

  await backend.stop();
  assert.deepEqual(await exit, [requested(0)]);
  assert.deepEqual(backend.lastExit, requested(0));
  assert.equal(backend.url, undefined);
  assert.equal(readFileSync(marker, 'utf8'), 'stopped', 'the lifespan of the app ended');
  assert.equal(await portIsOpen(url), false);
});

for (const url of ['http://192.168.1.20:8006', 'https://127.0.0.1:8006', 'http://127.0.0.1', 'http://127.0.0.1:0',
  'http://127.0.0.1:99999', 'http://127.0.0.1:8006@evil.example', 'http://127.0.0.1.evil.example:8006', 'nothing']) {
  test(`EL-1 EL-2 a ready line with the address ${url} is refused`, async () => {
    const { backend, pid } = make('url', { argument: url, stopTimeoutMs: 100 });
    await assert.rejects(backend.start(), /address/i);
    assert.equal(alive(pid('pid')), false);
  });
}

test('EL-1 more calls of start share one process', async () => {
  const { backend, lines } = make('command');
  const [first, second] = await Promise.all([backend.start(), backend.start()]);
  assert.equal(first, second);
  assert.equal(await backend.start(), first);
  await backend.stop();
  assert.equal(lines.filter(line => line.startsWith('pid ')).length, 1);
});

test('EL-1 the arguments and the environment reach the backend as they are', async () => {
  const args = ['a b', '%PATH%', 'x & echo y', '^', 'say "hi"', 'a" & echo no & "b', '<|>()!;,=*?', '%FREEMOCAP_BACKEND_COMMAND%', 'C:\\folder with space\\', ''];
  const lines = [];
  const backend = new Backend(process.execPath, {
    args: ['-e', 'console.log(JSON.stringify([process.argv.slice(1), process.env.FIXTURE]))', '--', ...args],
    env: { FIXTURE: 'a & %PATH%' }, onOutput: line => lines.push(line),
  });
  await assert.rejects(backend.start());
  assert.deepEqual(JSON.parse(lines[0]), [args, 'a & %PATH%']);
});

test('EL-2 a missing program', async () => {
  const backend = new Backend(join(tmpdir(), 'no-such-backend'));
  const exit = once(backend, 'exit');
  await assert.rejects(backend.start(), /no-such-backend/);
  assert.notEqual((await exit)[0].code, 0);
  await backend.stop();
});

test('EL-2 an early end: the error holds the code and the last output', async () => {
  const { backend, exits } = make('early-exit');
  await assert.rejects(backend.start(), error => /\b2\b/.test(error.message) && /port is broken/.test(error.message));
  assert.deepEqual(exits, [{ code: 2, signal: null, requested: false }]);
});

test('EL-2 EL-6 an early end by a signal: the error names it', { skip: windows && 'Windows has no signals' }, async () => {
  const { backend, exits } = make('signal');
  await assert.rejects(backend.start(), /SIGKILL/);
  assert.deepEqual(exits, [{ code: null, signal: 'SIGKILL', requested: false }]);
});

test('EL-2 not ready in time: no process stays', async () => {
  const { backend, pid } = make('silent', { readyTimeoutMs: 1000, stopTimeoutMs: 100 });
  await assert.rejects(backend.start(), /ready/i);
  assert.equal(alive(pid('pid')), false);
});

test('EL-2 "never kill" does not count for a start that fails', async () => {
  const { backend, pid } = make('silent', { readyTimeoutMs: 100, stopTimeoutMs: Infinity });
  await assert.rejects(backend.start(), /ready/i);
  assert.equal(alive(pid('pid')), false);
});

test('EL-2 a failed start does not block the next one', async t => {
  const flag = markerFile(t);
  const { backend } = make('second-time', { argument: flag });
  await assert.rejects(backend.start());
  assert.equal(await backend.start(), 'http://127.0.0.1:9876');
  await backend.stop();
});

test('EL-3 much output on both pipes: all lines come, without the ready line', async () => {
  const { backend, lines } = make('loud');
  assert.equal(await backend.start(), 'http://127.0.0.1:9876');
  await backend.stop();
  assert.equal(lines.filter(line => line.startsWith('out ')).length, 20_000);
  assert.equal(lines.filter(line => line.startsWith('err ')).length, 20_000);
  assert.ok(!lines.some(line => line.includes('freemocap_ready')));
});

test('EL-3 a ready line in two pieces', async () => {
  const { backend } = make('split');
  assert.equal(await backend.start(), 'http://127.0.0.1:9876');
  await backend.stop();
});

test('EL-4 the shutdown command comes before the end of stdin', async () => {
  const { backend, exits } = make('command');
  await backend.start();
  await backend.stop();
  assert.deepEqual(exits, [requested(0)]);
});

test('EL-4 a stuck backend is killed after the time of this stop, with its child', async () => {
  const { backend, exits, pid } = make('stuck');
  await backend.start();
  assert.ok(alive(pid('child')));
  const before = Date.now();
  await backend.stop({ timeoutMs: 500 });
  const time = Date.now() - before;
  assert.ok(time >= 450 && time < 8000, `${time} ms`);
  assert.equal(exits[0].requested, true);
  assert.equal(alive(pid('pid')), false);
  await until(() => !alive(pid('child')), 'the child of the backend is still there');
});

test('EL-4 stop before ready', async () => {
  const { backend, exits } = make('silent', { stopTimeoutMs: 100 });
  const start = assert.rejects(backend.start());
  await sleep(300);
  await backend.stop();
  await start;
  assert.deepEqual(exits.map(exit => exit.requested), [true]);
});

test('EL-4 more calls of stop share one stop, also before the start and after the end', async () => {
  const { backend, exits } = make('command');
  await backend.stop();
  await backend.start();
  await Promise.all([backend.stop(), backend.stop()]);
  await backend.stop();
  assert.deepEqual(exits, [requested(0)]);
});

test('EL-5 Infinity never kills', async () => {
  const { backend, exits } = make('slow-stop');
  await backend.start();
  await backend.stop({ timeoutMs: Infinity });
  assert.deepEqual(exits, [requested(7)]);
});

test('EL-6 an end that the app did not ask for, and then a new start', async () => {
  const { backend, exits, pid } = make('dies');
  await backend.start();
  const first = pid('pid');
  await once(backend, 'exit');
  assert.deepEqual(exits, [{ code: 3, signal: null, requested: false }]);
  await backend.start();
  assert.notEqual(pid('pid'), first);
  await backend.stop();
});

test('EL-6 an end while a helper process holds the output open', async t => {
  const { backend, exits, pid } = make('leaves-helper');
  await backend.start();
  t.after(() => { try { process.kill(pid('helper')); } catch { /* It ended already. */ } });
  await until(() => exits.length === 1, 'the end was not told');
  assert.deepEqual(exits, [{ code: 3, signal: null, requested: false }]);
});

test('EL-7 the backend stops by itself after a crash of the app', async t => {
  assert.ok(existsSync(python), `No Python at ${python}: run "uv sync --group dev" in packages/server`);
  const marker = markerFile(t);
  const owner = spawn(process.execPath, [file('./fixtures/owner.mjs'), python, pythonFixture, marker], { stdio: ['ignore', 'pipe', 'inherit'] });
  t.after(() => owner.kill('SIGKILL'));
  const url = await new Promise((resolve, reject) => {
    createInterface({ input: owner.stdout }).once('line', resolve);
    owner.once('exit', code => reject(new Error(`the app ended with ${code}`)));
  });
  assert.equal(await portIsOpen(url), true);
  owner.kill('SIGKILL');
  await until(() => readFileSync(marker, 'utf8') === 'stopped', 'the backend is still there');
  await until(async () => !await portIsOpen(url), 'the port is still open');
});

test('EL-8 a start during a stop waits for the end of the old process', async () => {
  const { backend, exits, pid } = make('slow-stop');
  await backend.start();
  const first = pid('pid');
  const stop = backend.stop();
  await backend.start();
  assert.deepEqual(exits, [requested(7)], 'the old process ended before the new one was ready');
  await stop;
  assert.equal(alive(first), false);
  assert.ok(alive(pid('pid')));
  await backend.stop();
});

test('EL-8 the last call wins: a stop after a start that still waits', async () => {
  const { backend, lines } = make('slow-stop');
  await backend.start();
  const first = backend.stop();
  const start = assert.rejects(backend.start());
  await Promise.all([first, backend.stop(), start]);
  await sleep(200);
  assert.equal(lines.filter(line => line.startsWith('pid ')).length, 1, 'no second process');
});

test('EL-14 the program in the packaged app', t => {
  const before = process.resourcesPath;
  t.after(() => { process.resourcesPath = before; });
  process.resourcesPath = join('app', 'resources');
  assert.equal(packagedBackend('my_server'), join('app', 'resources', 'app.asar.unpacked', 'my_server', windows ? 'my_server.exe' : 'my_server'));
});
