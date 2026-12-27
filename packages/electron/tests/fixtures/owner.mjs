// An app that the test kills: it starts the program of its arguments as its backend, and tells the address.
import { Backend } from '../../dist/backend.js';

const [executable, ...args] = process.argv.slice(2);
console.log(await new Backend(executable, { args }).start());
setInterval(() => {}, 1000);
