# T18: web UI updates for human-driven sessions

For the README, web UI section:

- Removed the header `Goal:` bar, the Start/Goal form, and the **Resume** button from **Session Controls** (`src/roundtable/web/static/index.html`, `src/roundtable/web/static/app.js`), leaving the composer as the single place to start or resume a session by sending a message alongside **Pause**, **Skip Turn**, **End Session**, and **Restart Hub**.
- Added dynamic composer placeholder hints for `lobby`, `paused`, and `ended` states, plus a live header badge (`#restart-vote-badge`) surfacing open consensus restart proposals (`status.restart`).
