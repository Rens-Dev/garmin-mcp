#!/bin/sh
# Install or restart the garmin-mcp LaunchAgent for the current user (run on the Mac that hosts the server).
# Usage: ./deploy/install-launchagent.sh [public-host]
#   public-host defaults to this Mac's Tailscale name (e.g. my-mac.tailnet-name.ts.net).
set -e
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
UV="$(command -v uv || true)"
# Over SSH, Homebrew is often not on the PATH.
for candidate in /opt/homebrew/bin/uv /usr/local/bin/uv "$HOME/.local/bin/uv"; do
  if [ -z "$UV" ] && [ -x "$candidate" ]; then UV="$candidate"; fi
done
if [ -z "$UV" ]; then
  echo "uv not found; install it first: brew install uv" >&2
  exit 1
fi
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
HOST="${1:-$("$TS" status --json 2>/dev/null | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null)}"
if [ -z "$HOST" ]; then
  echo "No public hostname found; pass it: $0 <host>" >&2
  exit 1
fi
PLIST="$HOME/Library/LaunchAgents/nl.garmin-mcp.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
sed -e "s#__HOME__#$HOME#g" -e "s#__PROJECT__#$PROJECT#g" -e "s#__UV__#$UV#g" -e "s#__PUBLIC_HOST__#$HOST#g" \
  -e "s#__TZ__#${GARMIN_MCP_TZ:-Europe/Brussels}#g" "$PROJECT/deploy/nl.garmin-mcp.plist" > "$PLIST"
launchctl bootout "gui/$(id -u)/nl.garmin-mcp" 2>/dev/null || true
# bootout is asynchronous: wait until the old service is gone before bootstrapping.
i=0
while launchctl print "gui/$(id -u)/nl.garmin-mcp" >/dev/null 2>&1 && [ $i -lt 20 ]; do sleep 0.5; i=$((i + 1)); done
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "loaded: $PLIST (public host: $HOST)"
