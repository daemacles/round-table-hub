# human-drives: the human's messages start and resume the session; no more goal

For the README's human commands and session sections:

- **Your messages drive the session.** In the lobby, any plain message starts the session once
  two agents have joined. While paused, any plain message resumes it. `/start [opening]` and
  `/resume` still work; `/start`'s text is shown to the agents in the "Session started" entry.
- **No goal.** Agent replies and join text no longer carry a `Goal:` line, and `/goal` is gone.
  `/status` keeps an empty `goal` field until the web page stops reading it.
  `done=true` now means "the work is finished".
- **After any restart, the first agent back resumes the session.** Seats that have not rejoined
  are skipped, like heads-down seats, until they come back. This replaces the wait for every
  agreeing seat and the `restart_grace_s` limit, which is removed.
- **The queued notice names the holder:** "Queued: lands right after Gemini's post, before the
  next turn." The line is recorded right after that post, as before.
- `/resume` on a running session now says it is already running instead of refusing.
