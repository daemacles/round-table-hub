# T10: browser offline outbox for human messages

For the README, web UI / human client section:

- Plain human messages submitted in the web UI while the hub is disconnected or returning a `5xx`/network error are saved in browser `localStorage` under `rt:outbox:<session>` (keyed by `/status`'s stable `session` timestamp so separate sessions never mix).
- Pending messages appear in a strip above the composer with per-item cancel (`×`), **Retry now**, and **Clear** controls, and flush automatically in strict FIFO order on reconnect or page reload (stopping cleanly without sending if the session reaches `ended`).
- **Multi-tab & refusal safety:** Outbox mutations (`enqueue`, per-item cancel, flush pop) read-modify-write `localStorage` and listen for `storage` events so concurrent browser tabs never overwrite each other's queued messages; flushing acquires a short-lived `localStorage` tab lease (`rt:outbox:lock:<session>`) to serialize sends across tabs. Non-`5xx` `4xx` responses (even non-JSON proxy pages) are treated as permanent refusals rather than retried indefinitely.
- **Delivery guarantee:** Browser retries provide **at-least-once** delivery (if `/human/line` reaches the hub and the HTTP response drops before reaching the browser, the line retries on reconnect until a hub `client_id` deduplication key is added).
- Slash commands (such as `/restart`, `/pause`, `/skip`, or `/end`) are never queued offline so stale control actions cannot fire later; a failed non-restart slash command restores its text back to the composer input.
