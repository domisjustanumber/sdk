import electron from 'vite-plugin-electron';
import { defineConfig } from 'vite';

const backend = 'http://127.0.0.1:17853';
const output = { build: { outDir: 'build/main', emptyOutDir: false } };

export default defineConfig({
  build: { outDir: 'build/page' },
  // In development the page has one address too: Vite passes the requests on to the backend.
  server: { proxy: { '/status': backend, '/websocket': { target: backend, ws: true } } },
  plugins: [electron([
    { entry: 'main.js', vite: output },
    {
      // The window of the package looks for its preload beside the main script.
      onstart: ({ reload }) => reload(),
      vite: { build: { ...output.build, rollupOptions: { input: { preload: '../dist/preload.cjs' }, output: { format: 'cjs', entryFileNames: '[name].cjs' } } } },
    },
  ])],
});
