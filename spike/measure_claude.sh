#!/usr/bin/env bash
# Measures how long Claude Code lets one MCP tool call run, against spike/sleep_server.py.
#
# Starts one headless `claude -p` run per wait length on the ladder below, all in parallel. Each
# run calls `whoami` once, then `sleep` once, and reports each tool's result or exact error text.
# The spike server must already be listening. Results go to OUT_DIR, one file per run; the
# server's call log shows which calls finished and which were cut off.
#
# Usage: spike/measure_claude.sh OUT_DIR [TIMEOUT_MS]
#   TIMEOUT_MS, when given, is written as the server's `timeout` field in the MCP config,
#   to test whether Claude Code honours it for HTTP servers.
set -euo pipefail

out_dir=${1:?usage: measure_claude.sh OUT_DIR [TIMEOUT_MS]}
timeout_ms=${2:-}
mkdir -p "$out_dir"

# MCP config naming the spike server; the optional timeout field is the variable under test.
config="$out_dir/mcp.json"
if [[ -n "$timeout_ms" ]]; then
  printf '{"mcpServers":{"spike":{"type":"http","url":"http://127.0.0.1:8766/mcp","timeout":%s}}}\n' "$timeout_ms" >"$config"
else
  printf '{"mcpServers":{"spike":{"type":"http","url":"http://127.0.0.1:8766/mcp"}}}\n' >"$config"
fi

# Wait lengths in seconds, each run with progress notifications off and on.
ladder=(30 55 65 120 300 610)

for secs in "${ladder[@]}"; do
  for progress in false true; do
    prompt="Call the spike whoami tool once. Then call the spike sleep tool exactly once with seconds=${secs} and progress=${progress}. Do not retry any call. Reply with the exact text each tool returned, or the exact error text if a call failed, and nothing else."
    # Run from an empty directory so no project instructions are loaded.
    (cd "$out_dir" && claude -p "$prompt" \
        --mcp-config "$config" --strict-mcp-config \
        --allowedTools mcp__spike__sleep mcp__spike__whoami \
        --output-format json >"run_${secs}_${progress}.json" 2>"run_${secs}_${progress}.err") &
  done
done
wait
echo "all runs finished"
