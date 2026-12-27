import { app } from 'electron';
import { Backend, openWindow, packagedBackend, stopBeforeQuit } from '../dist/index.js'; // In your app: '@freemocap/electron'.

const backend = app.isPackaged
  ? new Backend(packagedBackend('example-backend'), { args: [app.getVersion()] })
  : new Backend('uv', { args: ['run', '--project', '../../server', '--no-sync', 'python', 'backend/desktop_entry.py', app.getVersion()] });
stopBeforeQuit(() => backend.stop());

app.whenReady().then(() => {
  openWindow({ backend, startScreen: 'start.html', page: process.env.VITE_DEV_SERVER_URL });
});
app.on('window-all-closed', () => app.quit());
