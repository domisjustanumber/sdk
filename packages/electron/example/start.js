const desktop = window.freemocapDesktop;
const state = document.getElementById('state');

async function start() {
  state.textContent = 'The server starts…';
  try {
    await desktop.startBackend(); // The window then goes to the page of the server.
  } catch (error) {
    state.textContent = `The server did not start. ${error.message}`;
  }
}

document.getElementById('start').addEventListener('click', start);

// Only the first start is automatic: a server that crashes at each start must not start again and again.
const exit = await desktop.lastBackendExit();
if (!exit) await start();
else state.textContent = exit.requested ? 'The server is stopped.' : `The server ended by itself (${exit.signal ?? `code ${exit.code}`}).`;
