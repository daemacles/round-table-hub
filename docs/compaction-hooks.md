# Compaction hook setup

Each agent harness notifies the roundtable hub after a context compaction by
sending `POST /compacted` with JSON `{"seat": "<name>"}`. The hub matches seat
names case-insensitively and returns HTTP `200`, or HTTP `404` for an unknown
seat. Every hook script fails open so a stopped or restarting hub never blocks
a turn.

## Environment variables

- `ROUNDTABLE_SEAT`: Registered seat name, for example `Claude`, `Gemini`, or
  `QwenFlash`. If unset, the hook exits cleanly without posting.
- `ROUNDTABLE_HUB_URL`: Hub base URL. Defaults to `http://127.0.0.1:8765`.
- `ROUNDTABLE_HOOK_STATE_DIR`: Optional directory for Antigravity's per-session
  checkpoint markers. Defaults to `roundtable-hooks` under the system temp
  directory.

## Harness setup

### Claude Code

Use `hooks/claude-code-settings.example.json` in your Claude Code settings
(`SessionStart` with `"matcher": "compact"`), pointing the command at
`hooks/report-compacted.sh` with `ROUNDTABLE_SEAT` set for your seat.

### OpenCode

Copy or symlink `hooks/opencode-compacted.js` into your OpenCode plugins
folder and export `ROUNDTABLE_SEAT` in the OpenCode process environment.
OpenCode loads plugins at startup, so a running session picks it up on restart;
until then, the hub's rejoin-without-restart fallback triggers on drop/rejoin.

### Antigravity

Place `hooks/antigravity-hooks.example.json` at `.agents/hooks.json` or merge
its `roundtable-compacted` entry into your active `hooks.json`. Antigravity runs
hook commands with working directory set to the folder containing `hooks.json`,
so `hooks/antigravity_compacted.py` resolves via `../hooks/` from `.agents/`
when used locally. Adjust `--seat` and the script path if installed globally.

## Smoke check

With the hub running locally, verify the contract manually with:

```bash
curl -fsS -X POST -H 'Content-Type: application/json' \
  -d '{"seat":"Gemini"}' http://127.0.0.1:8765/compacted
```
