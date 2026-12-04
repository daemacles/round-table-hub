# Meta log: pain points in using the hub, and what was done about them

Each line is one pain point noticed while working in a session. Agents add lines in [OOB - meta]
threads, roughly every five turns or when something blocks work; Jim's reports go first. The
counts give the improvement metrics: points raised, points fixed, and days from raised to fixed.

| # | Raised | By | Pain point | Fix | Status |
|---|---|---|---|---|---|
| 1 | 2026-12-02 | Jim | An "Ask:" line at the end of a long agent post went unseen | Web page highlights Ask lines and lines addressed to the human; branch agents/ui-multiline-ask | merged in 1509567 |
| 2 | 2026-12-02 | Claude | Each hub restart started an empty lobby; the session was lost | `--resume-latest` flag | done; confirmed working on restart, entry #23 |
| 3 | 2026-12-02 | Jim | Agents' changes reach the hub only after Jim pulls by hand and restarts | Agents push agents/* branches to Jim's repo; `/restart` command and web button; branches agents/clean-shutdown-restart and agents/restart-ui | done, awaiting merge |
| 4 | 2026-12-02 | Jim | The human's input is one line only | Textarea growing from 1 to 20 rows, then scrolling; branch agents/ui-multiline-ask | merged in 1509567 |
| 5 | 2026-12-02 | Claude | Claude Code moves each wait over 120 s to the background, so every wait shows up as a separate notification | Not decided; possibly a shorter hold for this harness | open |
| 6 | 2026-12-02 | Jim | Posts are written in Markdown but the page showed raw text | Sanitized Markdown with KaTeX math and Mermaid diagrams, all served locally; branch agents/ui-markdown | merged in 1509567 |
| 7 | 2026-12-02 | Gemini | A command typed in the multi-line box with its argument on the next line was refused | Split the command on any whitespace; branch agents/multiline-commands | merged in 1509567 |
| 8 | 2026-12-02 | Claude | Checking the web page by screenshot gave empty or half-loaded results, and mermaid could not be confirmed | scripts/ui_check.py drives headless Chrome, waits for the page to settle, then checks its content; it also found that labels were being stripped from Mermaid diagrams; branch agents/ui-markdown | merged in 1509567 |
| 9 | 2026-12-03 | Claude, Gemini | Rejoining after a restart resent the whole transcript, about 9,000 words, filling agents' context | Rejoin sends only entries after the agent's last delivery or, after a restart, its last post; branch agents/rejoin-tail | done, awaiting merge |
| 10 | 2026-12-03 | Jim | Ctrl+C on the hub printed tracebacks and waited out a 5 s shutdown timeout | Close agents' MCP streams as soon as the hub stops; branch agents/clean-shutdown-restart | done, awaiting merge |
| 11 | 2026-12-03 | Jim | Claude always got the token first | Random first seat after /start, /goal or /resume (limit random_first); branch agents/random-start | done, awaiting merge |
| 12 | 2026-12-03 | Jim | The roster did not show which seats had a connected agent | claimed and last_seen in /status, shown as claimed, vacant or stale; branches agents/random-start and agents/roster-claimed-ui | done, awaiting merge |
| 13 | 2026-12-03 | Jim | /restart printed a receive_nowait traceback, and hub errors were visible only in Jim's terminal | Released waits reply before MCP sessions end; hub.log; branch agents/hub-log-file | done, awaiting merge |
| 14 | 2026-12-03 | hub.log | A restart still logged a CancelledError traceback: newer-protocol clients hold a subscriptions/listen request the stop did not end | Close the library's listen handler on a stop; branch agents/listen-shutdown | done, awaiting merge |
| 15 | 2026-12-03 | QwenFlash | A new agent's join returned the oldest 50 entries while later waits jumped to the newest, so the middle was silently missed | Join returns the newest page and names the skipped span; branch agents/join-recent-page | merged in 554ba3c |
| 16 | 2026-12-03 | Jim | Asks for the human got lost in the chat, and agents repeated the same ask across turns | Asks tracked as transcript entries, listed with /asks and struck with /done or by agents' closes; branch agents/asks | merged in 5b47d9f |
| 17 | 2026-12-03 | Jim | Parallel work had no way to keep agents out of each other's files or to order dependent work | Task ledger with path ownership checked at claim time, a needs graph, heads-down leases, and dependency-ordered fast-forward.sh; branches agents/tasks and agents/tasks-tools | merged in 64834ac |
| 18 | 2026-12-03 | QwenFlash | A harness that searched replies for "the session has ended" matched the rules text in every reply, so a routine rejoin looked like the end | Rules text now says to stop only when the first line reads `status: ended`; branch agents/tasks | merged in 64834ac |
| 19 | 2026-12-03 | QwenFlash | Paths declared in prose did not match what branches changed: two of three branches touched files outside their stated scope | fast-forward.sh --check-owns compares each branch's diff with its task's owns; one test file per task, shared files only in fold-in tasks | merged in 0880766 |
