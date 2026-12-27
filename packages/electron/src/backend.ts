/** The owned Python backend: EL-1 to EL-8 and EL-14 of specs/electron.md. No Electron import: the tests run in Node. */
import { execFile, spawn, type ChildProcess } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { join } from 'node:path';
import { createInterface } from 'node:readline';

export interface StopOptions {
  /** After this time the backend is killed. Default: `stopTimeoutMs`. `Infinity`: never. */
  timeoutMs?: number;
}

export interface BackendOptions {
  args?: string[];
  /** Added to the environment of the app. */
  env?: NodeJS.ProcessEnv;
  /** Default: 30 seconds. */
  readyTimeoutMs?: number;
  /** Default: 10 seconds. */
  stopTimeoutMs?: number;
  /** Each line of the backend, without the ready line. Default: stderr. */
  onOutput?: (line: string) => void;
}

export interface BackendExit {
  /** `null`: a signal ended it. Not 0 for a program that is missing. */
  code: number | null;
  signal: NodeJS.Signals | null;
  /** The app asked for the end. */
  requested: boolean;
}

interface Run {
  child: ChildProcess;
  /** It gives the reason of the end. */
  ended: Promise<string>;
  requested: boolean;
}

const windows = process.platform === 'win32';
const STOP_TIMEOUT_MS = 10_000;

/** It sends `ready` with the address, and `exit` at the end of each process that it started. */
export class Backend extends EventEmitter<{ ready: [string]; exit: [BackendExit] }> {
  readonly #executable: string;
  readonly #options: BackendOptions;
  #run: Run | undefined;
  #url: string | undefined;
  #lastExit: BackendExit | undefined;
  /** The result of `start()` for all its callers, until the next stop or end. */
  #starting: Promise<string> | undefined;
  #stopping: Promise<void> | undefined;

  constructor(executable: string, options: BackendOptions = {}) {
    super();
    this.#executable = executable;
    this.#options = options;
  }

  /** The address while the backend is ready. */
  get url(): string | undefined {
    return this.#url;
  }

  get lastExit(): BackendExit | undefined {
    return this.#lastExit;
  }

  /** The address, for example `http://127.0.0.1:50123`. A backend that runs is not started again. */
  start(): Promise<string> {
    if (this.#starting) return this.#starting;
    const starting: Promise<string> = Promise.resolve(this.#stopping).then(() => {
      if (this.#starting !== starting) throw new Error('The backend was stopped before its start');
      return this.#launch();
    });
    this.#starting = starting;
    starting.catch(() => { if (this.#starting === starting) this.#starting = undefined; });
    return starting;
  }

  stop({ timeoutMs = this.#options.stopTimeoutMs ?? STOP_TIMEOUT_MS }: StopOptions = {}): Promise<void> {
    this.#starting = undefined;
    this.#stopping ??= this.#end(timeoutMs).finally(() => { this.#stopping = undefined; });
    return this.#stopping;
  }

  async #end(timeoutMs: number): Promise<void> {
    const run = this.#run;
    if (!run) return;
    run.requested = true;
    run.child.stdin!.end('{"command":"shutdown"}\n');
    // setTimeout takes Infinity as 1 ms.
    const timer = timeoutMs === Infinity ? undefined : setTimeout(killTree, timeoutMs, run.child);
    await run.ended;
    clearTimeout(timer);
  }

  async #launch(): Promise<string> {
    const { args = [], env, readyTimeoutMs = 30_000, stopTimeoutMs = STOP_TIMEOUT_MS } = this.#options;
    const onOutput = this.#options.onOutput ?? ((line: string) => { process.stderr.write(`${line}\n`); });
    const child = spawnOwned(this.#executable, args, { ...process.env, ...env });
    // The backend can end before it reads the command. Its end comes as `close`.
    child.stdin!.on('error', () => {});

    const lastLines: string[] = [];
    const output = (line: string) => {
      lastLines.push(line);
      if (lastLines.length > 20) lastLines.shift();
      onOutput(line);
    };
    createInterface({ input: child.stderr! }).on('line', output);

    let tellEnd!: (reason: string) => void;
    const run: Run = { child, requested: false, ended: new Promise(resolve => { tellEnd = resolve; }) };
    this.#run = run;
    const finish = (code: number | null, signal: NodeJS.Signals | null, reason: string) => {
      if (this.#run !== run) return;
      this.#run = undefined;
      this.#url = undefined;
      // After a stop, `#starting` belongs to a newer start() that waits for this end.
      if (!run.requested) this.#starting = undefined;
      this.#lastExit = { code, signal, requested: run.requested };
      tellEnd(reason);
      this.emit('exit', this.#lastExit);
    };
    child.once('error', error => { if (child.pid === undefined) finish(null, null, error.message); });
    // `close` comes after the last output. A helper process that lives on can hold the pipes open, so they get one second.
    child.once('exit', () => { setTimeout(() => { child.stdout!.destroy(); child.stderr!.destroy(); }, 1000).unref(); });
    child.once('close', (code, signal) => finish(code, signal, `The backend ended with ${signal ?? `code ${code}`} before it was ready`));

    let timer: NodeJS.Timeout | undefined;
    try {
      const url = await new Promise<string>((resolve, reject) => {
        timer = setTimeout(() => reject(new Error(`The backend was not ready in ${readyTimeoutMs} ms`)), readyTimeoutMs);
        createInterface({ input: child.stdout! }).on('line', line => {
          const message = readyMessage(line);
          if (!message) output(line);
          else if (isBackendAddress(message.url)) resolve(message.url);
          else reject(new Error(`The backend gave a bad address: ${String(message.url)}`));
        });
        void run.ended.then(reason => reject(new Error(reason)));
      });
      if (run.requested) throw new Error('The backend was stopped before it was ready');
      this.#url = url;
      this.emit('ready', url);
      return url;
    } catch (error) {
      // A backend that was never ready saves nothing, so "never kill" does not count here.
      if (this.#run === run) await this.stop({ timeoutMs: Math.min(stopTimeoutMs, STOP_TIMEOUT_MS) });
      throw new Error([(error as Error).message, ...lastLines].join('\n'));
    } finally {
      clearTimeout(timer);
    }
  }
}

/** The program that `freemocap_sdk.bundle --name <name>` made, in the packaged app. */
export function packagedBackend(name: string): string {
  return join(process.resourcesPath, 'app.asar.unpacked', name, windows ? `${name}.exe` : name);
}

function readyMessage(line: string): { url: unknown } | undefined {
  try {
    const message = JSON.parse(line);
    return message?.event === 'freemocap_ready' ? message : undefined;
  } catch {
    return undefined;
  }
}

function isBackendAddress(url: unknown): url is string {
  const port = typeof url === 'string' && /^http:\/\/(?:127\.0\.0\.1|\[::1\]):(\d{1,5})$/.exec(url)?.[1];
  return Boolean(port) && Number(port) >= 1 && Number(port) <= 65535;
}

function spawnOwned(executable: string, args: string[], env: NodeJS.ProcessEnv): ChildProcess {
  // Its own process group, so that killTree reaches the helper processes.
  if (!windows) return spawn(executable, args, { env, detached: true, stdio: 'pipe' });
  // Node on Windows kills its direct child when the app dies, before the child can clean up. So that child is a hidden cmd.exe,
  // and the backend sees only the end of stdin. The command goes through a variable, because cmd.exe replaces %NAME% just once.
  const command = [`"${executable}"`, ...args.map(cmdArgument)].join(' ');
  return spawn(process.env.ComSpec ?? 'cmd.exe', ['/d', '/v:off', '/s', '/c', '"%FREEMOCAP_BACKEND_COMMAND%"'], {
    env: { ...env, FREEMOCAP_BACKEND_COMMAND: command }, windowsHide: true, windowsVerbatimArguments: true, stdio: 'pipe',
  });
}

function cmdArgument(text: string): string {
  // First the quotes that the program reads, then a caret before each character that cmd.exe reads.
  const quoted = `"${text.replace(/(\\*)"/g, '$1$1\\"').replace(/(\\+)$/, '$1$1')}"`;
  return quoted.replace(/[()\][%!^"`<>&|;, *?]/g, '^$&');
}

function killTree(child: ChildProcess): void {
  if (windows) {
    execFile('taskkill', ['/PID', String(child.pid), '/T', '/F'], error => { if (error) child.kill('SIGKILL'); });
    return;
  }
  try {
    process.kill(-child.pid!, 'SIGKILL');
  } catch {
    child.kill('SIGKILL');
  }
}
