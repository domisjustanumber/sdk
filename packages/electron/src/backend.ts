/** The owned Python backend: EL-1 to EL-8 and EL-14 of specs/electron.md. No Electron import: the tests run in Node. */
import { EventEmitter } from 'node:events';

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

/** It sends `ready` with the address, and `exit` at the end of each process that it started. */
export class Backend extends EventEmitter<{ ready: [string]; exit: [BackendExit] }> {
  constructor(executable: string, options: BackendOptions = {}) {
    super();
    throw new Error('Not implemented');
  }

  /** The address while the backend is ready. */
  get url(): string | undefined {
    throw new Error('Not implemented');
  }

  get lastExit(): BackendExit | undefined {
    throw new Error('Not implemented');
  }

  /** The address, for example `http://127.0.0.1:50123`. A backend that runs is not started again. */
  start(): Promise<string> {
    throw new Error('Not implemented');
  }

  stop(options?: StopOptions): Promise<void> {
    throw new Error('Not implemented');
  }
}

/** The program that `freemocap_sdk.bundle --name <name>` made, in the packaged app. */
export function packagedBackend(name: string): string {
  throw new Error('Not implemented');
}
