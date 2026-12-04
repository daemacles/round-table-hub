# T6: tell the table what a merge landed

For the README, operator section:

- After a successful run, `fast-forward.sh` prints the update an agent should post:
  `task_updates=[{"id": "T1", "status": "merged"}, ...]`, naming the tasks whose branches it
  actually merged. The hub never runs git, so without this the ledger keeps calling merged work
  `pushed` — and a task that needs one stays blocked there even though it is on `main`. Nothing is
  printed when there is no ledger, when a merged branch belongs to no task, or when the ledger
  already says merged.
- Branches the ledger does not know still merge, in date order, and are named as
  "not in the ledger", so a stray local branch cannot freeze the queue and the gap is still visible.
  With no ledger at all that line is suppressed; the missing-ledger note already covers it.
- `FAST_FORWARD_PYTHON` chooses the interpreter for the ledger calls. It defaults to
  `uv run python`; set it to a plain `python3` to run the script where uv is not.
