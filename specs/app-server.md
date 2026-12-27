# The app server: which hosts it answers, and its folder of UI files

Status: **approved by the owner on 2026-12-25 as rule SRV-17 of the player spec.** On 2026-12-26 the player moved to its own repository, SkellyMedia.
These two rules are about `create_app` of `freemocap_sdk.server`, so they stay here. The failing tests exist (`packages/server/tests/test_app.py`). The code does not.

- **APP-1** `create_app` gets `allowed_hosts`. A request with another host name gets 400, and a WebSocket with another host name is refused.
  The default is this computer only: `localhost`, `127.0.0.1` and `[::1]`, each with any port.
- **APP-2** `create_app` gets an optional folder of built UI files, `ui_folder`. It serves them at `/`, after the routes that `create_app` got.
  An address outside the folder gives 404.
  Each file is sent with `Cache-Control: no-cache`, so a browser shows the new page after an update of the app. The owner approved this addition on 2026-12-27.
