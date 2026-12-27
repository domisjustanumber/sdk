// No Electron here: this page works the same in each browser.
function show(text) {
  document.title = text;
  document.getElementById('state').textContent = text;
}

function connect() {
  const socket = new WebSocket('/websocket/connect');
  socket.onopen = () => socket.send('ping');
  socket.onmessage = async () => {
    const answer = await fetch('/status').then(response => response.json()).catch(() => undefined);
    if (answer?.ready) show('HTTP and WebSocket connected');
  };
  socket.onclose = () => {
    show('Not connected');
    setTimeout(connect, 1000);
  };
}

connect();
