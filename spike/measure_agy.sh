#!/usr/bin/env bash
# Measures how long Antigravity lets one MCP tool call run, against spike/sleep_server.py.
#
# Starts one headless `agy -p` run per wait length on the ladder below, all in parallel. Each
# run calls `whoami` once, then `sleep` once, and reports each tool's result or exact error text.
# The spike server must already be listening. Results go to OUT_DIR, one file per run; the
# server's call log shows which calls finished and which were cut off.
#
# The spike server is registered in a workspace-level `.agents/mcp_config.json` inside OUT_DIR,
# and its tools are approved for the session only with `--settings`, so the user's global
# Antigravity configuration is never touched.
#
# Usage: spike/measure_agy.sh OUT_DIR [TIMEOUT_SECONDS]
#   TIMEOUT_SECONDS, when given, is written as the server's `timeoutSeconds` field, to test
#   whether raising it lifts the limit.
set -euo pipefail

out_dir=$(realpath -m "${1:?usage: measure_agy.sh OUT_DIR [TIMEOUT_SECONDS]}")
timeout_s=${2:-}
mkdir -p "$out_dir/.agents"

if [[ -n "$timeout_s" ]]; then
  printf '{"mcpServers":{"spike":{"serverUrl":"http://127.0.0.1:8766/mcp","timeoutSeconds":%s}}}\n' "$timeout_s" \
    >"$out_dir/.agents/mcp_config.json"
else
  printf '{"mcpServers":{"spike":{"serverUrl":"http://127.0.0.1:8766/mcp"}}}\n' >"$out_dir/.agents/mcp_config.json"
fi
settings="{\"permissions\":{\"allow\":[\"mcp(spike/*)\"]},\"trustedWorkspaces\":[\"$out_dir\"]}"

# Wait lengths in seconds, each run with progress notifications off and on. Set LADDER to a
# space-separated list to override.
ladder=(${LADDER:-30 55 65 120 170 190 300 610})

for secs in "${ladder[@]}"; do
  for progress in false true; do
    prompt="Call the spike whoami tool once. Then call the spike sleep tool exactly once with seconds=${secs} and progress=${progress}. Do not retry any call. Reply with the exact text each tool returned, or the exact error text if a call failed, and nothing else."
    (cd "$out_dir" && agy -p "$prompt" --settings "$settings" --output-format text \
        >"run_${secs}_${progress}.txt" 2>"run_${secs}_${progress}.err") &
  done
done
wait
echo "all runs finished"
