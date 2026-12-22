# Hosting on a Mac

Claude on the web and on your phone only works with a server it can reach over HTTPS. This setup runs garmin-mcp on a Mac that is always on, behind [Tailscale Funnel](https://tailscale.com/kb/1223/funnel).

**Never expose the server without its key.** Anyone with the URL could write to your Garmin account. In HTTP mode the server always requires the key and answers 401 without it.

1. On that Mac, install and log in as in the [README](../README.md#setup). Do this in Terminal on the Mac itself: over SSH, macOS keeps the Keychain locked until you run `security unlock-keychain`.
2. Start the background service. It listens on `127.0.0.1:8765` only, starts when you log in and restarts after a crash.
   ```sh
   ./deploy/install-launchagent.sh
   ```
   It uses this Mac's Tailscale name as the public hostname. For another tunnel, pass the hostname as an argument.
   For another time zone, put `GARMIN_MCP_TZ=America/New_York` in front of the command.
3. Open the tunnel:
   ```sh
   /Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --bg 8765
   ```
4. Show the secret key:
   ```sh
   uv run garmin-mcp http-token
   ```
5. In Claude: Settings → Connectors → Add custom connector → `https://<your-mac>.<tailnet>.ts.net/mcp`, with the header `Authorization: Bearer <key>`.

## Good to know

- Log: `~/Library/Logs/garmin-mcp.log`.
- Restart, for example after logging in again: `launchctl kickstart -k gui/$(id -u)/nl.garmin-mcp`.
- New key: `uv run garmin-mcp http-token --rotate`, then restart the service and update the connector.
- *421 Misdirected Request* means the public hostname is missing or wrong: run the install script again with the right one.
- `upload_activity` with `path` reads files on the Mac that hosts the server. From elsewhere, use `content_base64`.
- Use one server per Garmin login. Two servers would both renew the same token, and Garmin may revoke one.
- To stop: `launchctl bootout gui/$(id -u)/nl.garmin-mcp`, and close the tunnel with `Tailscale funnel reset` (this removes every Funnel on that Mac).
