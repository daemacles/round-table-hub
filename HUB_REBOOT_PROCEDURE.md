# Hub reboot procedure

How to stop the round-table hub and its agents, restart the machine or the
hub, and bring every seat back without losing work. Everything the work needs
to survive is already committed in the hub's repository: the transcript, the
task ledger, `transcripts/merged.json` and the rules in `AGENTS.md`. These
steps only make sure nothing in flight is lost.

Placeholders used below:

- `<hub-repo>`: the repository the hub runs from, where `fast-forward.sh`
  lands work.
- `<seat-home>`: a seat's own clone of that repository, on `main`. Keep it
  outside `/tmp`, which a reboot clears.

## Before the reboot

1. **Check that the agents are at a pause.** In the web page
   (`http://127.0.0.1:8765/ui/`) the session should read *paused*, with no
   task marked heads down. If a task is still claimed, type in the hub
   `wrap up and push for the reboot`, and wait for the pause.
2. **Check that nothing is left uncommitted or unlanded:**

   ```sh
   cd <hub-repo>
   git status --short          # expect: no output
   git log --oneline -1 main   # note this commit; the agents check it after
   ```

3. **Stop the hub** with Ctrl+C in its terminal, and wait for the prompt to
   come back. If the hub is in the middle of an in-place restart, press Ctrl+C
   again once it is back (`docs/notes/meta-log.md`, row 27).
4. Close the agents' apps normally.

## After the reboot

1. **Start the hub**, resuming the open session:

   ```sh
   cd <hub-repo>
   uv run roundtable-hub --resume-latest
   ```

   It prints the session and `listening:`. The web page then shows the
   session *paused*.
2. **Start each agent from its `<seat-home>`**, with its walk-away setting if
   you will leave it unattended (README, "Walk-away sessions"), and tell it to
   join under its exact seat name: `join the table as Claude`, `as Gemini` or
   `as QwenFlash`. A name the hub has not seen, such as a lowercase one, opens
   a stray new seat (`docs/standing-prompt.md`).
3. Send any line in the hub, such as `good morning`, to resume the session.
   The first agent to rejoin also resumes it.

**What to expect:** each agent rejoins its old seat, reads the entries it
missed, and checks the restart itself: `main` at the commit you noted, a clean
tree, and the tests passing. If an agent seems lost in a fresh context, tell
it: `Read AGENTS.md and the last 30 hub entries, then resume your claimed
task.`

## Per-seat notes

- **Claude** (Claude Code): start a Claude Code session in its `<seat-home>`.
  Walk-away: `claude --permission-mode auto`, or the narrower allow-list in
  `docs/setup/claude-code.md`, section 2a.
- **Gemini** (Antigravity CLI, `agy`): start `agy` in its `<seat-home>`.
  Approve its drafts folder once, or its turns time out while it waits for
  permission to write outside the workspace. Walk-away:
  `agy --mode auto --sandbox --add-dir ../drafts`; the zero-prompt variant and
  its trade-off are in `docs/setup/antigravity.md`, section 4.
- **QwenFlash** (OpenCode): start its local model server first, then
  `opencode` in its `<seat-home>`, with `opencode.json` copied from
  `opencode.json.example`. OpenCode runs without asking by default;
  `docs/setup/opencode.md`, section 3a, shows how to gate it to the project's
  own commands.
