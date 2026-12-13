#!/usr/bin/env bash
# One-time Mac setup: connect Claude Desktop and Claude Code to the experiment-design MCP
# server on Databricks Apps through the local bridge (fresh Databricks token on every call).
#
#   bash setup_mac.sh
#
# Override defaults with env vars: DATABRICKS_HOST, APP_URL, PROFILE, SERVER_NAME.
set -euo pipefail

DATABRICKS_HOST="${DATABRICKS_HOST:-https://dbc-dd15e83c-35cd.cloud.databricks.com}"
APP_URL="${APP_URL:-https://mcp-experiment-design-7474644718983346.aws.databricksapps.com}"
PROFILE="${PROFILE:-free}"
SERVER_NAME="${SERVER_NAME:-experiment-design}"
RAW="https://raw.githubusercontent.com/DatasciencewithSai/sample-size-calculator-ab-test/main/mcp_server/bridge/databricks_bridge.py"
HOME_DIR="$HOME/.mcp-bridge"
PY="$HOME_DIR/venv/bin/python"
BRIDGE="$HOME_DIR/databricks_bridge.py"
DESKTOP_CFG="$HOME/Library/Application Support/Claude/claude_desktop_config.json"

step() { printf "\n\033[1m==> %s\033[0m\n" "$*"; }

step "1/6 Databricks CLI"
if ! command -v databricks >/dev/null 2>&1; then
  command -v brew >/dev/null 2>&1 || { echo "Install Homebrew first: https://brew.sh"; exit 1; }
  brew tap databricks/tap
  # Newer Homebrew refuses formulas from third-party taps until they are trusted.
  # databricks/tap is Databricks' official tap for the CLI.
  if brew help trust >/dev/null 2>&1; then
    echo "Trusting the official databricks/tap (required by newer Homebrew)"
    brew trust databricks/tap
  fi
  brew install databricks/tap/databricks
fi
DBX_BIN="$(dirname "$(command -v databricks)")"
databricks -v

step "2/6 Python environment for the bridge ($HOME_DIR)"
mkdir -p "$HOME_DIR"
[ -x "$PY" ] || python3 -m venv "$HOME_DIR/venv"
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q "mcp>=1.10,<2" databricks-sdk httpx

step "3/6 Bridge script"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/databricks_bridge.py" ]; then
  cp "$SCRIPT_DIR/databricks_bridge.py" "$BRIDGE"
else
  curl -fsSL "$RAW" -o "$BRIDGE"
fi
echo "installed $BRIDGE"

step "4/6 Databricks sign-in (profile: $PROFILE)"
if ! databricks auth token -p "$PROFILE" >/dev/null 2>&1; then
  echo "A browser window will open; approve the sign-in."
  databricks auth login --host "$DATABRICKS_HOST" --profile "$PROFILE"
fi
PATH="$DBX_BIN:$PATH" "$PY" - "$APP_URL" "$PROFILE" <<'PYEOF'
import sys, httpx
from databricks.sdk.core import Config
url, profile = sys.argv[1], sys.argv[2]
r = httpx.get(url + "/health", headers=Config(profile=profile).authenticate(), timeout=60, follow_redirects=False)
if r.status_code != 200 or "ok" not in r.text:
    sys.exit(f"Health check failed: HTTP {r.status_code}. Is the app Running? (Free Edition stops apps after 24h; press Start on the app page.)")
print("server health:", r.text)
PYEOF

step "5/6 Claude Desktop"
mkdir -p "$(dirname "$DESKTOP_CFG")"
[ -f "$DESKTOP_CFG" ] && cp "$DESKTOP_CFG" "$DESKTOP_CFG.bak.$(date +%Y%m%d%H%M%S)"
"$PY" - "$DESKTOP_CFG" "$SERVER_NAME" "$PY" "$BRIDGE" "$APP_URL/mcp" "$PROFILE" "$DBX_BIN" <<'PYEOF'
import json, os, sys
cfg_path, name, py, bridge, url, profile, dbx_bin = sys.argv[1:]
cfg = {}
if os.path.exists(cfg_path) and os.path.getsize(cfg_path):
    with open(cfg_path) as f:
        cfg = json.load(f)
cfg.setdefault("mcpServers", {})[name] = {
    "command": py,
    "args": [bridge, "--url", url, "--profile", profile],
    # Claude Desktop starts servers with a minimal PATH; the SDK needs the databricks CLI for tokens.
    "env": {"PATH": f"{dbx_bin}:/usr/bin:/bin:/usr/sbin:/sbin"},
}
with open(cfg_path, "w") as f:
    json.dump(cfg, f, indent=2)
print("added", name, "to", cfg_path)
PYEOF

step "6/6 Claude Code"
if command -v claude >/dev/null 2>&1; then
  claude mcp remove "$SERVER_NAME" -s user >/dev/null 2>&1 || true
  claude mcp add --scope user --env "PATH=$DBX_BIN:/usr/bin:/bin" "$SERVER_NAME" -- \
    "$PY" "$BRIDGE" --url "$APP_URL/mcp" --profile "$PROFILE"
else
  echo "Claude Code CLI not found; to add later run:"
  echo "  claude mcp add --scope user --env PATH=$DBX_BIN:/usr/bin:/bin $SERVER_NAME -- $PY $BRIDGE --url $APP_URL/mcp --profile $PROFILE"
fi

printf "\n\033[1mDone.\033[0m Quit and reopen Claude Desktop (Cmd+Q), then ask:\n"
echo '  "How many weeks would a paywall test need to detect a 10% lift in purchase conversion?"'
echo "In Claude Code, run /mcp to see $SERVER_NAME connected."
