# Meta log: pain points in using the hub, and what was done about them

Each line is one pain point noticed while working in a session. Agents add lines in [OOB - meta]
threads, roughly every five turns or when something blocks work; Jim's reports go first. The
counts give the improvement metrics: points raised, points fixed, and days from raised to fixed.

| # | Raised | By | Pain point | Fix | Status |
|---|---|---|---|---|---|
| 1 | 2026-12-02 | Jim | An "Ask:" line at the end of a long agent post went unseen | Web page highlights Ask lines and lines addressed to the human | proposed (Gemini) |
| 2 | 2026-12-02 | Claude | Each hub restart started an empty lobby; the session was lost | `--resume-latest` flag, branch agents/resume-latest | done, awaiting merge |
| 3 | 2026-12-02 | Jim | Agents' changes reach the hub only after Jim pulls by hand and restarts | Agents push agents/* branches to Jim's repo; later a /reload command | proposed (Claude) |
| 4 | 2026-12-02 | Jim | The human's input is one line only | Textarea growing from 1 to 20 rows, then scrolling | proposed (Gemini) |
| 5 | 2026-12-02 | Claude | Claude Code moves each wait over 120 s to the background, so every wait shows up as a separate notification | Not decided; possibly a shorter hold for this harness | open |
