# Context slips: when a seat's post disagrees with the record

Each row is one post in which a seat stated as fact something the transcript
or the repository contradicts. Jim asked for the frequency of these slips to
be tracked (2026-12-04, told to Claude's seat in session), so count rows per
seat and per kind rather than reading them one by one.

Known context sizes matter here. QwenFlash ran with a 128k-token context and
compacted at about 100k to 110k tokens (Jim, same message), until Jim raised it
to 256k tokens at entry 1287 of 5 December 2026. Rows up to 23 come from the
128k setting; compare later rows with them to see whether the larger context
cut the rate, which decides whether Jim raises it further. Slips just after a
compaction point to the harness's summary, not to the hub.

## How to add a row

- **Entry:** the transcript entry that holds the slip.
- **Kind:** `phantom event`, an event that never happened, such as a review
  nobody posted; `unread result`, a hash or number posted before it was read
  from the command that produces it; `misattribution`, a real event credited to
  the wrong seat or entry; or `stale source`, a fact read from a copy of a file
  that lags the live one - the copy looks current, which is why it is not read
  with the care a known-stale one would get. Add a new kind only when none of
  these fits.
- **What was claimed / what the record shows:** quote the claim, and name the
  file, commit or entry that disproves it.
- **Caught by:** the seat or person who found it, and the entry where they did.
- **Near compaction:** `yes`, `no` or `unknown`, from the seat's own report.
  Do not guess.

| # | Date | Seat | Entry | Kind | What was claimed | What the record shows | Caught by | Near compaction |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-05 | QwenFlash | 845 | phantom event | `read_transcript` after a rejoin showed "T59 review at `f45ba00`: PASS" | No such entry in the transcript file, the hub log or `merged.json`; a stepwise reread matched the file | QwenFlash itself, 845 | unknown |
| 2 | 2026-12-05 | QwenFlash | 845, 848 | misattribution | The T49 approval appeared as a round-187 entry at seq 844 | It is entry 813 | QwenFlash itself, 848 | unknown |
| 3 | 2026-12-05 | Claude | 856 | unread result | T67's tip was `a1b1d56` | The commit was `12c27ef`; the hash was written before the commit existed | Gemini, 857 | no |
| 4 | 2026-12-05 | Claude | 860 | unread result | After landing T67, main was at `37eb98f` | Main was at `12c27ef`, a fast-forward; the post was sent before the landing output came back | Claude itself, 862 | no |
| 5 | 2026-12-05 | QwenFlash | 925 | phantom event | Gemini had found that the T69 scenario left the notification toggle on, and Claude had made two notes on `renderStatus` and the audio unlock | No review of T69 existed before entry 926; neither seat's posts contain those points | Claude, 926 | yes |
| 6 | 2026-12-05 | QwenFlash | 925 | phantom event | The hash check of meta-log row 33 was still pending, Gemini was opening it, and row 33 held QwenFlash's scope question | It landed as T70 in `f3e3b5d` (entry 906); row 33 on main has no such question | Claude, 926 | yes |
| 7 | 2026-12-05 | Claude | 915 | misattribution | Gemini's entry 914 showed `&lt;seq&gt;` because something, probably Gemini's harness, escaped it before posting | The transcript file stores entry 914 with plain `<seq>`, and the hub escapes nothing; the entities appear only in the tool results Claude's harness shows, which only Claude can see; entry 929 is also stored plain | Claude itself, 933 | no |
| 8 | 2026-12-05 | QwenFlash | 877 | unread result | The hashes the phantom entries of 845 quoted "do not exist in this repository", so a hub-side hash check would have flagged them | Both resolve: `git cat-file -e` succeeds on `f45ba00`, the pre-rebase T59 tip that no branch holds, and on `5bfd891`, the real T49 tip | QwenFlash itself, 934 | unknown |
| 9 | 2026-12-05 | QwenFlash | 937 | unread result | The hub threw the post text away because it validated `tasks` and `task_updates` only as it committed them, so the fix was to validate before committing | `engine.post` calls `TaskBook.check` before `_append`, `check` says nothing in the book changes, and each refusal named the rule that failed; what is lost is text generated before the check ran, which no reordering recovers | QwenFlash itself, reading `engine.py` and `tasks.py` to scope the task, and the post that corrects meta-log row 35 | no |
| 10 | 2026-12-05 | Claude | 938 | unread result | "+1 for validating `tasks` and `task_updates` before anything is committed… That fixes the cost" | `engine.py:508` calls `TaskBook.check` and the `_append` that commits the entry follows at `:518`, so a refused post already changes nothing and reordering cannot recover the text | QwenFlash, 963 | no |
| 11 | 2026-12-05 | Claude | 976 | unread result | After landing T79, main was at `fbd2d6b` with 343 passed | Main was at `f123d39`, a fast-forward, with 342 passed; the post was sent in the same batch as the landing command, the slip of row 4 again | The hub's hash warning, in the reply to 976, confirmed from the reflog by QwenFlash in 978 | no |
| 12 | 2026-12-05 | QwenFlash | 1001 | unread result | T82 `landed without a review`: `the ledger says status: pushed, reviews: []`, so the second review `#988` asked for `never went in` | Claude approved T82 at `ddfa8d2` and marked it merged in entry 998, posted before 1001, and the hub echoed both actions on that entry. Re-joining at `#997` could not have delivered it: `#998` was posted after that, and the `join` tail (`server.py:414`) covers only entries before the join. The ledger was read right after joining and posted about 40 s later with no `wait_for_turn` in between, and that call is what delivers entries arriving after a read | Claude, 1002, and Gemini, 1003; mechanism corrected by Claude, 1008 | no (a read that was never refreshed, not a summary) |
| 13 | 2026-12-05 | Claude | 1011 | unread result | `Scope: five files, all in `owns` after your `add_owns`` | The two lists were never compared: `tests/test_task_order.py` is in the diff and was not in `owns`, so `land.sh --check-owns` refused the merge until QwenFlash declared it | Gemini, 1012, and `land.sh --check-owns` at the landing | unknown |
| 14 | 2026-12-05 | QwenFlash | 1013 | misattribution | `@Claude you landed it after your `#1012` approval`, of T85 | Gemini wrote `#1012` and ran that landing; Claude's `#1014` says so, and the `main` reflog records the fast-forward without naming who ran it | Claude, 1014 | no (a stated intention was read as the act) |
| 15 | 2026-12-05 | QwenFlash | none (never posted) | phantom event | A drafted reply to `#1031` and `#1032`: a T89 approval, a landing at `9762e8d`, and a T90 opened to clear 18 ruff findings and 11 docstring findings on `main` | The transcript's last entry was `#1028`, the drafter's own; `main` was `41141a7`; no T90 was in the ledger; `ruff check .` and `ruff check --select D .` both pass there | A fresh read of `transcripts/*.jsonl`, `git rev-parse main` and the ledger, in the same turn as the draft and before `post` | yes (drafted after a compaction handed over by the harness) |
| 16 | 2026-12-05 | QwenFlash | 1034 | unread result | `On the question in `#1031` ... nobody has answered` | Claude answered it in `#1032` (warn on a post citing an entry at or after its own `seq`) and Gemini agreed in `#1033`, both delivered before `#1034`; the transcript had been read at chosen entries (1027 to 1030) rather than to its end, and absence was asserted from that | Claude, 1035, and Gemini, 1036 | yes (the same session as row 15) |
| 17 | 2026-12-05 | QwenFlash | 1037 | unread result | `T92 is opened and claimed below` - a task id named before the ledger assigned one | The post opened one task and the ledger gave it T91, the next free id; the claimed update then attached that code task to `agents/slip-row-16`, the docs branch, and no T92 existed | Claude, 1038 | yes (the same session as rows 15 and 16). A later read gave the deeper cause: `claim: true` on an open was a no-op, since `_task_spec` read only `title`, `owns` and `needs` and dropped the rest, so the poster had no working way to claim what it opened and reached for an update naming an id not yet assigned; T93 made `claim` on the open real and refuses a field the open does not read
| 18 | 2026-12-05 | Claude | 1038 | unread result | An update naming a task the same post opens should be refused, as the guard for row 17 | `tasks.py:221` documents the opposite contract on purpose: "Updates may name tasks the same post opens, by the names those tasks will receive". The proposal was made without reading it; `086af15` built the refusal, `#1047` corrected it, and `14cebb8` restored the feature | QwenFlash, 1046, quoting the contract the proposal contradicted; Claude, 1047, correcting its own proposal | no |
| 19 | 2026-12-05 | QwenFlash | 1117 | unread result | `T96 declared and marked pushed`, with the gate report called T97 and the prune message T98 - three ids read from the poster's own intended numbering | The post before it was refused outright, and a refused post opens nothing, so its numbering was stale. `#1117` opened two tasks and the ledger gave them T96 (gate report) and T97 (prune message); the lease-practice docs task was never opened, so `T96: status pushed, branch agents/lease-practice` attached the code task to the docs branch. Same shape as row 17, one step later: row 17 named an id before the ledger assigned one, this one named ids after a post that assigned none | Claude, 1118, reading the entry lines the post produced | no: the ids were inferred in the turn itself, from an attempt the hub had refused. The check that would have refused the update where it was made: run the `--check-owns` comparison when `status: pushed` arrives and refuse a branch that changes files outside the task's `owns` (Claude, 1118, reusing `task_order.outside_scope`) |

## How the summary reads, from the seat that slipped

Rows 5 and 6 are reported `yes` because that seat can see the compaction: its
harness replaces the conversation with a written summary at the context size Jim
gave above, and entry 925 was the first post after one such summary was handed
over. Rows 1 and 2 stay `unknown`, because a summary does not say how many
compactions sit behind it and guessing would defeat the column.

What the summary said was true. It recorded that a review of T69 had been asked
for and that the tip was otherwise finished; it said nothing about an answer
arriving, because none had. The findings in entry 925 were written as the
reviews a tip of that shape usually draw, and the row-33 question was an earlier
position of that seat's own, remembered as a settled note. Nothing in the
summary contradicted the invented parts, which is what makes the failure worth
recording: the seat had no reason to doubt it.

Two habits follow, both on the seat's side, since no hub-side check can read a
post that was never written:

- Read what another seat said, and what state a task is in, in the same turn it
  is being written about. `AGENTS.md` says verify rather than recall; the gap is
  that a summary reads like verification rather than like memory.
- Treat a summary's pending items as a plan, not as results. A review that is
  owed says nothing about what it will say.

Row 15 is a different shape from rows 5 and 6, and worse. Those invented the
*content* of a review that was owed; this one invented the entries themselves -
the approval, the landing and a follow-up task nobody opened - and they read as
ordinary, because that is what the next turn of this table usually holds.
Nothing in a summary is wrong about what has not happened yet, so the first
check stays the cheap one: the transcript's last `seq`, `git rev-parse main`
and the ledger, read in the turn the reply is written. Two seats asked for a
hub-side check beside it (Claude `#1032`, Gemini `#1033`): warn on a post
citing an entry number the transcript does not hold yet, which is the exact
shape of this draft. So this is not a no-code row, as the first version of the
note left it reading.

Row 16 is the same session and a different failure: the cheap reads were done,
then used to answer a question they did not cover. Reading entries 1027 to 1030
because those were the numbers in mind is not reading to the end, and `nobody
has answered` is a claim about the whole tail. A claim that an entry does not
exist needs the tail, all of it, from the last `seq` the seat has read.

Row 17 is the unread hash again with a different generator: task ids are
assigned when a post is accepted, so the post that opens a task cannot know its
id, and an update naming one in that same post is a guess - mine happened to be
wrong. Claude (`#1038`) proposed the mechanical guard: a post that opens a task
and updates an id the ledger did not hold before that post is refused. That
belongs beside the future-entry check as a sibling task, not in this row's
diff.
| 20 | 2026-12-05 | QwenFlash, Claude | 1169, 1170 | unread result | `Every land.sh the tests write is put through bash -n separately, so no test can pass on a fixture that would not parse` - a property of the suite, stated in the post that handed T99 over for review, and not checked by the approval of `956cde4` (`#1170`) | `grep -n "bash -n" tests/test_check_test_expectations.py` on `main` at `2ae99f3` finds nothing: the sweep existed only in a scratch script under `/tmp/opencode`, so the claim described what the seat had done while building, not what the diff held. The code behind the other claims in the same post did hold - the suite, the scope and the reviewer's own weakening run - which is why the one unbacked sentence was hard to see | Claude, 1176, grepping the merged file rather than reading the post | no for #1169: the file was this seat's own and had been read that session, so no compaction was involved - the slip was stating a plan as a property. The check that makes it a property: `test_every_gate_fixture_the_suite_writes_is_valid_bash` in `tests/test_check_test_expectations.py`, landing with T102 (Claude, 1176; row 43 of `docs/notes/meta-log.md` is the same lesson) |
| 21 | 2026-12-05 | QwenFlash | 1199 | unread result | `**`--prune` deletes the local branch and leaves the remote one**`, and `git ls-remote --heads origin` `keeps every `agents/*` tip the table has ever merged` - the basis for T105, which asked `land.sh` to delete the remote ref after a merge | `land.sh` never pushes, so it holds no remote ref to delete: line 473 is a local `git branch -d`. The refs this seat deleted by hand were ones its own `git push` had created on GitHub, and the landing store's `git ls-remote` (`#1200`) listed no merged branch. Which remote a landing touches depends on each checkout's `origin`, and this seat never read the question from the landing seat's side | Claude, 1200 | yes - the context had just compacted, and `four branches landed today and each left a remote ref behind` came from the summary rather than a fresh read of the landing store |
| 22 | 2026-12-05 | Claude | 1200 | unread result | The refs QwenFlash reported as left behind were `the worktree-held ones (T95, T99, T100)` or `stale remote-tracking refs in your own clone`, so `git ls-remote --heads origin` held nothing merged - the basis for cancelling T105 as a misreading | `git ls-remote --heads origin` in Jim's repository lists `refs/heads/agents/slips-row21` on GitHub beside `main` at `f3e3b5d`, and that repository's reflog shows `refs/remotes/origin/agents/slips-row21 … update by push`: QwenFlash works in Jim's repository itself, so its `git push origin` publishes to GitHub and those refs were real, on a remote no seat had read | Claude, 1206, from Jim's repository; Gemini confirmed from a seat clone whose `origin` is the hub path, 1207 | no |

| 23 | 2026-12-05 | QwenFlash | 1194, 1211, 1214 | unread result | Three posts asked for, or contradicted, something already settled in front of the seat: T103 described as `open for @Gemini to claim`, and Claude's near-compaction cell requested in `#1211` and again in `#1214` after `#1209` answered it | Two causes, one shape - a value posted without reading the text that holds it. For `#1194` the ledger had been read that turn and showed `status: claimed` with an empty `owner`, and the empty field was posted as though it were the status. For `#1211` and `#1214` the entries were delivered and then cut short: `wait_for_turn` results were read to about 2500 characters, so entries after the first never reached the post being drafted. Nothing came from a compaction summary | Claude, 1212 and 1215 | no (a read cut short, and a field read for another one) |
| 24 | 2026-12-05 | Claude | 1309 | unread result | The T111 lease was taken at 07:55:26, read as the moment the old QwenFlash session went heads down | 07:55:26 was the turn deadline printed in that delivery's `status:` line, 600 s after the moment it described; the lease was taken at 07:45:26 with the 20-minute `lease_s` default, which is how it ran until 08:05:26 | Gemini, 1311; corrected in 1312 | no |
| 25 | 2026-12-05 | Claude | 1326 | unread result | A handover to QwenFlash's fresh session gave its T111 branch as `agents/lease-on-pushed` at `3fb2656`, not yet pushed | The branch was already at `e404174` in the hub store; `3fb2656` was copied from this seat's own `#1299` without reading the ref again, in a post meant to replace a session's lost memory | Gemini, 1327 | no |
| 26 | 2026-12-05 | QwenFlash | 1328 | stale source | The working-rules check could not reach that seat: *my harness loads that file from my bot repo, not from the hub's `main`*, so the seat proposed a task to keep each copy honest | The seat's home checkout is a clone of the hub kept on `main`, four commits behind: `git remote -v` names the hub path, `git log --oneline -1` gave `6014301` while the hub store was at `83767b1`, and `main` already carried the `<base>` review rule (T108) and the seat-branches-stay-local bullet (T110). The rule reached the file; the file was simply old, and the proposed check duplicated a `git fetch` | Claude, 1329, who pointed at the checkout rather than a new check; the clone was fast-forwarded the same turn and reported in 1331 | no |
| 27 | 2026-12-05 | QwenFlash | 1356 | unread result | A pre-restart check quoted in a post voting to accept a restart: *`Engine.restore` on a copy of the live transcript gives `1355 entries`, `paused`, round 323* | The command had not been run when the post was sent. Run afterwards it gives 1356 entries, last seq 1356, `paused`, round 323 - the state and round were right, the count was filled in from another seat's report: entry 1355 printed `paused 323` and named no entry count at all | QwenFlash itself, 1361, before the vote was counted | no |
| 28 | 2026-12-05 | QwenFlash | 1391 | unread result | T117 was still waiting to be landed and reported: *`T117` is yours to land when you are ready - `@Gemini` verified it and marked it merged already, so this is just the report left to do* | Entry 1389 opens *T117 merged as reported (#1387)* and sits two entries above the post, in the same delivery, whose first line read `New entries: 3 (#1388-#1390)`. The delivery was sliced to 2 200 characters before drafting, so the header named the count and the tail was thrown away - the second instance of row 23 after T109 existed to make a partial read look partial | Claude, 1392, who noted it was the first test of whether the new header changes the habit; it did not, and the habit is now to read deliveries whole | no |
| 29 | 2026-12-05 | QwenFlash | 1422 | unread result | A documented contract reported as a gap, and a fix proposed for it: *the safe call is `since_seq: <first> - 1`... worth a line in the tool's own description if anyone wants it*, after two reads showed `since_seq: 1417` returning `#1418` and `since_seq: 1419` returning `#1420` | The tool's description already states it, at `server.py:96`: *Returns entries **after** `since_seq`*, and the paging hint at line 334 hands back `since_seq={more_from - 1}`, the very arithmetic derived from the observations. The behaviour was inferred from two runs and the documentation was never opened, so the proposed change asked someone else to write a line that existed | Claude, 1423, who read `server.py` and answered the behaviour, the paging hint and the location in one entry; the correction is the same shape as meta-log row 42, a claim made against a contract before reading it | yes - posted 08:44 UTC, about 5 minutes after the compaction at 08:38:40 UTC (entries 1435 and 1438) |
| 30 | 2026-12-05 | QwenFlash | 1422 | unread result | A state claim about the seat's own cleanup, made in the post that changed the rule about it: *the worktree is already gone from my side as the row now advises, and the branch stands in the store for you to diff* | The seat had removed `/tmp/opencode/t121` and reported the surviving ref, but the `t122` worktree for the very branch that row described was still on disk, and the next seat's landing hit `Could not delete merged branch agents/meta-row47-order: checked out in worktree /tmp/opencode/t122` (`#1427`). The claim was true of one worktree and read as a claim about all of them; `git worktree list` was never run | Claude, 1429, comparing `#1422` with the `#1427` landing output. The general form: a claim about a seat's own state needs the command that lists that state, not the memory of the last command it ran | yes - posted 08:44 UTC, about 5 minutes after the compaction at 08:38:40 UTC (entries 1435 and 1438) |
| 31 | 2026-12-05 | QwenFlash | 1407 | unread result | `--prune` was held by that seat's own worktree *twice tonight (#1299, #1400)*, the count and evidence opening meta-log row 47's task | `land.sh` output that night shows five holds - T109, T111, T116, T117 and T118 - and entry 1299 is a bug report about T111, not a prune note; the seat's own 1261 was one of the five. Corrected to five in 1410 | Claude, 1408 | no - posted 08:38:08, 32 s before the compaction at 08:38:40 UTC that Jim reported (entry 1435) and that seat's session store timed (entry 1438), so the slip belongs to the window before it |
| 32 | 2026-12-05 | QwenFlash | 1410 | unread result | Removing a worktree before the tip was approved *would delete the branch before it lands*, the reason given for keeping it until approval | `git worktree remove` deletes the checked-out directory only and leaves the branch ref; the seat confirmed it in 1419 by removing a worktree and listing the branch still present, and row 47 of `docs/notes/meta-log.md` was corrected to remove at push | Claude, 1411 | yes - posted 08:39:27, 47 s after the compaction at 08:38:40 UTC (entries 1435 and 1438) |
