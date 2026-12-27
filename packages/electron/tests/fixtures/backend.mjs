// A backend in Node with one wrong behaviour for each mode: `node backend.mjs <mode> [argument]`.
import { spawn } from 'node:child_process';
import { existsSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { createInterface } from 'node:readline';

const [mode, argument] = process.argv.slice(2);
const readyLine = url => JSON.stringify({ event: 'freemocap_ready', url, pid: process.pid }) + '\n';
const ready = () => process.stdout.write(readyLine('http://127.0.0.1:9876'));
const onInput = listener => createInterface({ input: process.stdin }).on('line', listener);
const idle = () => setInterval(() => {}, 1000);

console.log(`pid ${process.pid}`);
switch (mode) {
  case 'url': process.stdout.write(readyLine(argument)); idle(); break;
  case 'early-exit': console.error('port is broken'); process.exitCode = 2; break;
  case 'signal': process.kill(process.pid, 'SIGKILL'); break;
  case 'second-time':
    if (!existsSync(argument)) { writeFileSync(argument, ''); process.exitCode = 2; break; }
    ready();
    onInput(() => process.exit(0));
    break;
  case 'page': {
    // A backend with a page, on the same port each time. /die ends it as a crash.
    const server = createServer((request, response) => {
      if (request.url === '/die') process.exit(3);
      response.setHeader('content-type', 'text/html').end('<title>Backend page</title>');
    }).listen(Number(argument), '127.0.0.1', () => process.stdout.write(readyLine(`http://127.0.0.1:${server.address().port}`)));
    onInput(() => process.exit(0));
    break;
  }
  case 'silent': idle(); break;
  case 'loud': {
    // Far more than a pipe holds, on both pipes, before the ready line.
    for (let i = 0; i < 20_000; i++) { console.log(`out ${i} ${'x'.repeat(100)}`); console.error(`err ${i} ${'x'.repeat(100)}`); }
    ready();
    onInput(() => process.exit(0));
    break;
  }
  case 'split': {
    const line = readyLine('http://127.0.0.1:9876');
    process.stdout.write(line.slice(0, 20));
    setTimeout(() => process.stdout.write(line.slice(20)), 100);
    onInput(() => process.exit(0));
    break;
  }
  case 'stuck': {
    // It ignores the command and the end of stdin, and has a child.
    const child = spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000)'], { stdio: 'ignore' });
    console.log(`child ${child.pid}`);
    ready();
    idle();
    break;
  }
  case 'slow-stop': ready(); idle(); onInput(() => setTimeout(() => process.exit(7), 1500)); break;
  case 'leaves-helper': {
    // Its helper process lives on and holds the output open.
    const helper = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 20_000)'], { stdio: ['ignore', 'inherit', 'inherit'] });
    console.log(`helper ${helper.pid}`);
    ready();
    setTimeout(() => process.exit(3), 200);
    break;
  }
  case 'dies': ready(); setTimeout(() => process.exit(3), 200); break;
  case 'command': ready(); idle(); onInput(line => process.exit(line === '{"command":"shutdown"}' ? 0 : 9)); break;
}
