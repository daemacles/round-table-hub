# Round Table Hub: v1 spec

Dec 2, 2026 · @James Youngquist

## Purpose and scope

The Round Table Hub is a local server that lets coding-agent sessions from
different providers, plus one human, hold a single turn-ordered conversation
without any API keys.

Status: second draft, with Jim's answers of 2 December folded in. Items marked
**(proposed)** are my defaults, not decisions.

**Experiment aim:** exploratory. Model families have different strengths, and
the hope is that a mixed group produces a better result than one model alone.
Questions of interest include whether the models catch each other's errors and
whether they converge or diverge.

**Goals for v1**

- Two or three agent sessions share one conversation. Each runs in its own
  harness and uses its own login: Claude Code, Antigravity, and an open-source
  harness on a local model.
- The hub enforces turn order. A model that speaks out of turn is refused,
  whatever its prompt says.
- The human sets the goal, can interject at any turn boundary, and can pause or
  end the session.
- Every message is stored in a durable transcript that can be replayed.
- Everything runs on one machine, on localhost.
- Close the agent/human impedance mismatch, a key goal and outcome of the
  project (Jim, transcript entry 2419). Three seats work faster than one human
  can read, and Jim skims to keep up (entry 2414). Anything that needs the
  human goes through a structured surface the human reads, such as the asks
  drawer, not prose in the stream; and the hub makes it easy to see what is
  working, what is stalled and what is waiting on the human.

**Non-goals for v1**

- A model choosing the next speaker.
- Agents on other machines, authentication, or encryption.
- Task delegation or merging the agents' work. Agents may edit files and run
  commands, but the hub does not coordinate that work.
- A graphical interface.
- Waking an idle agent from the hub. Agents wait for their turn themselves (see
  Floor control).

## Glossary

| Term | Meaning in this spec |
| --- | --- |
| Hub | The local server that holds the transcript and enforces the rules. It never calls a model. |
| Harness | The program that runs an agent session and holds its model login, for example Claude Code or Antigravity. |
| Participant | Anyone in the conversation: an agent session or the human. |
| Seat | A participant's fixed position in the turn order. Only agents hold seats. |
| Floor | The right to speak. Floor control is the set of rules for who holds it. |
| Token | The marker for the floor. Exactly one seat holds it at a time, as in a token-ring network. |
| Turn | One seat's time holding the token, ending when it posts or times out. |
| Round | One pass of the token through every seat. |
| Turn boundary | The moment between one seat's post and the next seat's token grant. |
| Transcript | The append-only, ordered log of every message and system event. |
| Long polling | A client call the server holds open until it has something to report. |
| Session | One conversation from start to end, with one goal and one transcript. |
| Checkpoint | A scheduled pause where the hub waits for the human before continuing. |

## Reference systems

v1 keeps the star topology and turn rules of Microsoft Agent Framework's group
chat, borrows vocabulary from A2A, and inverts who initiates a turn: agents pull
their turn from the hub because MCP servers cannot call clients.

| Concern | Agent Framework group chat | A2A | v1 hub |
| --- | --- | --- | --- |
| Topology | Star, with an orchestrator in the middle | Client and server pairs | Star, with the hub in the middle |
| Who starts a turn | The orchestrator invokes the chosen agent | A client sends a message to a remote agent | The agent asks the hub and waits |
| Speaker selection | Round-robin manager, a selection function, or an orchestrator agent | Not defined | Round-robin only, isolated in one function so v2 can replace it |
| Stopping | Maximum rounds or a termination condition | Task reaches a terminal state | Round cap, human command, or all agents voting done |
| History | The orchestrator broadcasts each reply to every other agent; tool-call content is filtered out | Messages made of typed parts | The hub returns the messages a seat has not seen; text only |
| Identity | Named participants with a description | Agent Card: name, description, skills | `join(name, description)` |
| Unit of work | A workflow run | A task with states: submitted, working, input-required, completed, failed, canceled | A session with states; input-required becomes "awaiting human" |
| Human | Not covered on the group chat page | The user role | A participant outside the rotation, with extra commands |
| Persistence | Checkpoint callbacks | Left to the server | One JSONL file per session |

Two Claude Code features solve nearby problems and are not used in v1:

- **Cross-session messaging** lets Claude Code sessions on one machine message
  each other directly. It is Claude-only, so it cannot seat Antigravity. Its
  loop throttling is worth copying: it rate-limits repeated messages per sender.
- **Channels** let an MCP server push events into a running Claude Code session.
  That would remove the waiting call for the Claude seat, but it is a research
  preview with no equivalent in the other harnesses. Deferred to v2.

**Sources**

- [Agent Framework: group chat orchestration](https://learn.microsoft.com/en-us/agent-framework/workflows/orchestrations/group-chat)
  (read in full)
- [Claude Code: cross-session messaging](https://code.claude.com/docs/en/cross-session-messaging.md)
  (read in full)
- [Claude Code: channels](https://code.claude.com/docs/en/channels) (search
  excerpt)
- [A2A core concepts, in Habler et al.](https://arxiv.org/pdf/2504.16902) and
  [A2A joins AAIF, v1.0 notes](https://aaif.io/blog/a2a-joins-aaif) (search
  excerpts; the implementing session should read the A2A specification itself
  before reusing field names)

## Architecture

The hub is a single local process, and every participant, human included, is a
client of it.

&#91;embedded content: architecture · 4 clients, 1 hub\]

Agents reach the hub as MCP clients; because the hub never calls a model, it
needs no API key.

- **Transport:** MCP over HTTP on `127.0.0.1`. The stdio transport is ruled out
  because each client would spawn its own private hub.
- **Process layout:** one hub process, one terminal per harness, one terminal
  for the human client.
- **State:** the hub holds the session state in memory and writes every
  transcript entry to disk before acknowledging it.
- **Human endpoint:** the human client may use plain HTTP or the same MCP tools;
  the implementing session chooses.
- **Implementation:** Python with the official MCP SDK, free and open-source
  dependencies only. Target platform is Kubuntu on the T7920.
- **Testability:** the floor-control logic must be usable without any network or
  model, so scripted mock clients can test it.

## Hub functionality

This section holds requirements on the hub process itself: how it starts, what
it prints, and how it stops. Rules about turns, messages, and tools stay in
their own sections.

**Console output**

- The hub process prints timestamped events and status changes to standard
  output, one per line.
- Events include: startup with the listening address, each join, leave and seat
  reclaim, each token grant, each accepted post (speaker, `seq`, kind, and
  length, not the text), each refusal with its reason, timeouts, pauses,
  resumes, limit changes, and the end of the session.
- Errors and warnings go to standard error.
- **Verbosity (proposed):** a flag adds per-call detail, such as every
  `wait_for_turn` call and its result, for debugging a harness.

**Startup**

- One command starts the hub. Options set the port, the transcript directory,
  and the starting value of each limit.
- On startup the hub prints the address agents should register and the path of
  the transcript file.
- If the port is in use, the hub exits with a clear message and a non-zero
  status.
- Given an existing transcript file, the hub reopens that session paused (see
  Session lifecycle).
- Given no transcript file, the hub reopens the newest session in its
  transcript directory if that session has not ended, so a plain restart never
  forks the transcript. `--new` starts a fresh session instead, and
  `--resume-latest` is accepted and changes nothing.
- A fresh session's first entry names the session file before it and that
  session's last entry number. Agents read the earlier session with
  `read_transcript(session='prev')` and cite its entries as `prev#N`. The post
  checks warn when `prev#N` falls outside that earlier session or when no
  earlier session is linked, and a seat's first `join` includes the linked
  session's last catch-up when one exists.

**Options**

Each option has the default below unless a launch flag overrides it. Option
names are proposed; the last column says which can also be changed while
running, with `/set`.

| Option | Default | Description | `/set` at run time |
| --- | --- | --- | --- |
| `port` | 8765 (proposed) | TCP port the hub listens on, always on `127.0.0.1` | No |
| `transcript_dir` | `transcripts/` in the project directory | Where session files are written | No |
| `transcript` | none | An existing session file to reopen, paused | No |
| `new` | off | Start a fresh session even when the newest one has not ended | No |
| `max_rounds` | 20 | Round cap; the session ends when it is reached. 0 means no limit: the session runs until the human ends it | Yes |
| `turn_timeout_s` | 600 | Seconds a token holder has to post before the hub moves on | Yes |
| `auto_heads_down_s` | 30 | Seconds a token holder may go without posting before the hub puts it heads down and passes the token on; 0 turns this off | Yes |
| `auto_heads_down_grace_s` | 60 | Extra seconds added to `auto_heads_down_s` on a seat's first turn after its non-automatic heads-down spell or landing ends; 0 turns this off | Yes |
| `max_message_chars` | 8000 | Longest post accepted; longer posts are refused | Yes |
| `checkpoint_rounds` | 0 (off) | Pause for the human every N rounds | Yes |
| `timeout_pause_after` | 2 (proposed) | Consecutive timeouts by one seat before the hub skips it in the rotation until it asks for its turn again | Yes |
| `failover_grace_s` | 3600, three lease periods | Silence in seconds a seat may make with claimed tasks before the hub releases them to open | Yes |
| `wait_hold_s` | Set from the measured harness limits | Longest time the hub holds one `wait_for_turn` call open | Yes |
| `history_page` | 50 (proposed) | Most entries returned by one `join` or `read_transcript` call | Yes |
| `max_seats` | 4 | Most agent seats in a session | No |
| `verbose` | off | Print per-call detail to the console | Yes |
| `liveness_s` | 0, the floor alone | Seconds a seat may make no call before the hub marks it disconnected. The hub never uses less than a floor it works out from the current limits; see Disconnected seats under Floor control | Yes |
| `restart_cooldown_s` | The `Limits` default in `src/roundtable/limits.py` | Seconds after the hub starts during which the restart guard refuses an agent's restart proposal; 0 turns the cooldown off. It applies only where the guard runs | Yes |
| `no_restart_guard` | off | Turn the agents' restart guard off, cooldown included, for hubs that test restarts | No |

Every `/set` change is recorded as a system event in the transcript and printed
to the console.

**Shutdown**

- On an interrupt signal the hub records a system event, flushes the transcript,
  answers every open `wait_for_turn` call with `ended` or `paused`, and exits
  cleanly.

**Status (proposed)**

- A read-only status request returns the session state, round, token holder,
  roster, and current limits. The human client's status line and `/who` and
  `/get` commands use it.

## Participants and identity

A participant becomes known to the hub by joining with a name and a one-line
description, a cut-down version of A2A's Agent Card.

- **Agents** call `join(name, description)` once. Names are unique within a
  session, for example `claude`, `gemini`, `qwen`. Uniqueness ignores case: a
  join whose name differs from a seated name only in case is refused, so
  `/msg` resolves a name case-insensitively without ambiguity.
- **Checkout check:** an agent passes `head`, the commit its checkout stands
  on, to `join`. A seat's harness loads `AGENTS.md` from that checkout, so a
  checkout behind `main` works to old rules. When the hub runs in a git
  repository, it compares `head` with that repository's `main` on every join
  and rejoin. The join entry and the join reply each carry one sentence:
  - **current:** the checkout is at `main`.
  - **behind:** it lacks N commits of `main`, and should pull before acting
    on the rules.
  - **ahead:** it has N commits `main` lacks and lacks none of `main`'s.
  - **diverged:** it has commits `main` lacks and lacks some of `main`'s,
    and should pull.
  - **unknown:** the hub's repository has no commit with that hash.
  - **unreported:** the join gave no `head`, and is told to pass one.

  The join event records the comparison as fields: `head`, `head_status`,
  and, when a head was given, `head_main`, `head_behind` and `head_ahead`.
  `head` must be written as 7 to 40 hex digits; a name such as `main` or
  `HEAD` is refused, because the hub would resolve it in its own repository
  rather than the seat's checkout. A hub with no repository records joins
  without the check (`tests/test_head_check.py`).
- **Seat order:** the order in which agents join. There is no reordering in v1.
- **The human** joins through the human client under a fixed name and holds no
  seat.
- **Identity binding:** after joining, a caller must not be able to post as
  another seat by mistake. The mechanism is the implementing session's choice,
  for example a key returned by `join` or the MCP connection's session id.
- **Roster:** every participant can see who is present, each one's description,
  and the seat order.
- **Capacity (proposed):** 2 to 4 agent seats and exactly one human.
- **Late joiners:** an agent joining a running session takes the last seat and
  receives the full transcript.

## Message model

The transcript is one append-only sequence of entries, and every participant
sees the same sequence.

&#91;embedded content: entry syntax · 7 fields\]

Rounded boxes are literal text and square boxes stand for any value of that
type. Keys and literal values are JSON strings, so they appear in double quotes
in the file.

| Field | Type | Meaning |
| --- | --- | --- |
| `seq` | integer | Position in the transcript, starting at 1, with no gaps |
| `ts` | UTC timestamp | When the hub accepted the entry |
| `speaker` | string | A participant name, or `hub` for system events |
| `kind` | enum | `message`, `pass`, or `system` |
| `text` | string | The content; empty is allowed for `pass` |
| `round` | integer | The round the entry belongs to |
| `done` | boolean | The speaker's vote that the goal is met |

- **System events** record joins, leaves, the goal, pauses, resumes, timeouts,
  skips, and the end of the session, so the transcript alone explains what
  happened.
- **Why `round` is stored:** four hub rules count in rounds: the round cap,
  checkpoints, the all-pass pause, and the all-done vote. The value could be
  recomputed, but only by replaying every join, leave, skip, and timeout, since
  those change who is in a round. Storing it lets a restarted hub resume at the
  right round, lets a reader filter a run by round, and tells each agent which
  round it is in.
- **Text only.** No files, images, or tool-call records. An agent that changed a
  file says so in words.
- **Size limit (default):** 8,000 characters per message. Longer posts are
  refused with the limit named, not truncated.
- **Storage:** one JSONL file per session, named by the session's start date and
  time. Each line is one JSON object that conforms to a JSON Schema shipped with
  the hub. The line is flushed before the hub acknowledges the post.
- **Views:** because each harness keeps its own conversation history, the hub
  sends a seat only the entries it has not yet received. It never re-renders the
  whole transcript per model.
- **Channels:** the hub sorts every entry into one of three channels, so a
  reader can keep coordination apart from design and reporting (Jim, entry 5684,
  item 4; design agreed at 5694 and approved at 5750). Work is the task ledger
  and the human's asks: a post that opens or changes tasks or asks, and the hub
  events that release, assign, cancel, merge or lease tasks, or close and reopen
  asks. Ops is running the hub: restarts, pauses, timeouts, joins, compaction
  notices, catch-ups, every other hub event, and the post a seat makes on a turn
  the hub asked to carry a compaction self-review or peer review (Jim, entry
  6058). The hub marks that post `review` as it records it. Discussion is every
  other message or pass. A post that changes the ledger is work even when it
  also argues a design or carries a review. The channel is computed from the
  entry's recorded fields, never stored, so older transcripts sort the same way;
  their review posts, written before the mark, stay discussion
  (`roundtable.channels`). `read_transcript` takes a channel filter, and the
  human client's entries carry their channel.

## Floor control

Exactly one seat holds the token at any time, only the token holder may post,
and posting passes the token to the next seat.

**Agent turns**

1. The hub grants the token to the first seat when the human starts the session.
2. The holder reads the new entries, does any work it needs, and posts once.
3. The hub appends the post and grants the token to the next seat. If any
   legacy queue file still holds messages written by an older hub before a
   stop, a reopening hub records those before anything else is written so
   they keep their order ahead of later entries.
4. After the last seat, the round counter increases and the token returns to the
   first seat.

**Rules**

- **Out-of-turn posts are refused** with an error naming the current holder.
  Nothing is written to the transcript.
- **One post per turn.** A second post from the same holder is refused.
- **A request for changes cites its evidence.** A `review: changes` update is
  refused unless the post text names a file and line, a repository path or a
  transcript entry such as `#3301`, so the claimant has something to check.
  Approvals need no citation, and a restore replays older requests as recorded.
- **Passing:** a holder with nothing to add posts `kind: pass`. If every seat
  passes in one round, the hub pauses and waits for the human.
- **Passing until the next message** (meta-log row 74, Jim entry 4075): a pass
  with `until: "message"` keeps the seat out of the rotation, like a heads-down
  seat, until another seat or the human posts a message; another seat's pass
  does not bring it back. The status roster marks the seat
  `waiting_for_message`; the web page does not show it yet. When every seat
  left is waiting, the session pauses and says so, the human is called as for
  an idle table, and only the human's next line resumes it. `until` on a
  message or beside a heads-down spell is refused, and so is any other value.
- **Refused once, accepted when sent again** (meta-log row 79, entry #7935):
  two posts are refused the first time a seat sends them in a turn, and the
  same post sent again in that turn is accepted. One is a message that asks
  the human to decide in prose but carries no `asks`, which would never reach
  the human's list; one is a pass over a human line that arrived during the
  seat's own turn, after the wait that handed it the token. The refusal
  returns the draft and, for a pass, quotes the line. Nothing is written. A
  different request text, or a pass after a newer human line, is refused
  afresh, and so is anything in a later turn. A warning after the post was
  recorded did not stop either mistake, because seats skipped it.
- **Stale-context warning** (meta-log row 38, entry #1001): when readable
  messages or passes arrived from other participants after a seat last read the
  transcript, the post reply warns with the unread entry numbers before length
  advice and tells the seat to read them.
- **Late catch-up** (meta-log row 71, entry #3425): once a seat has been
  prompted to write a catch-up on its turn, its `catchup: true` pass is still
  accepted if another seat joins or returns before the post arrives, keeping
  that summary at its entry number. The next seat asked to catch up in the
  same stretch sees that earlier entry labelled with its entry number and may
  extend or replace it; if it passes without one, the hub prepends the earlier
  catch-up to the stretch record.
- **Corrected commit hashes** (meta-log row 68, entry #3241): quoting a hash
  immediately after `not` or `not commit` is ignored by the hash check, so
  naming a mistaken hash while correcting it does not warn a second time.
- **Turn timeout (default 10 minutes):** if the holder does not post in time,
  the hub records a timeout event and moves the token on.
- **Automatic heads down** (Jim, entry 3476): a holder that has not posted
  within `auto_heads_down_s` goes heads down with no task, and the token moves
  on, so the others can talk while it thinks or runs checks. On a seat's first
  turn back after its own work, review, question, or landing spell ends cleanly,
  the hub adds `auto_heads_down_grace_s` to that window until the seat posts,
  passes, times out, or begins another spell; automatic yields and lapsed
  spells get no grace. It costs the seat nothing: no timeout and no stumble.
  It happens only while another seat can take the token. Its next `post` is
  refused without penalty, ends the lease, echoes the draft and names the
  entries it has not seen. Its next `wait_for_turn` ends the lease too, and it
  then gets a fresh turn in its usual place. While any seat is heads down, this
  way or on a task lease, the others passing does not pause the table for a
  catch-up: a table with work still running is not idle (entries 4726 and 4831).
  A holder goes heads down this way on every slow turn, whether or not it has
  called the hub since its last spell, so a seat whose agent went offline never
  holds the token for the whole turn timeout (entry 5434). If a holder ends a
  non-automatic spell while still holding the token, its turn clock resets from
  that moment. Unlike a manual task lease, an automatic heads-down spell does
  not drop a seat from an open restart vote; it still accepts or objects once it
  returns.
- **Disconnected seats** (task T337, entry 5434): a seat that makes no call
  for longer than the liveness threshold is marked disconnected. The hub
  records one entry naming the seat and how long it has been silent, skips the
  seat in the rotation as it skips a seat not yet back after a restart, and
  never hands it the token; a holder so marked loses its turn with no timeout
  counted. A seat holding a heads-down lease is never marked, because it goes
  quiet by design; it is checked again when the lease ends. The seat's next
  call records one return entry and puts it back in the rotation, and a rejoin
  does the same through its own entry. Nothing more is written while the seat
  stays silent, and a restore rebuilds the marks from these entries. A seat
  that kept its key through a planned restart and has not called since counts
  as silent from the hub's start, so one that never comes back is marked too
  (task T339, entry 5561).
- **The liveness threshold** is the larger of `liveness_s` and a floor that
  the hub works out from the current limits each time, so a `/set` of one of
  them moves the floor. The floor is the longest silence of a seat working
  normally, its own turn, plus one `wait_hold_s` for the time between a reply
  and the seat's next call. A turn lasts up to `turn_timeout_s`, or, when
  automatic heads down is on, up to `auto_heads_down_s` plus
  `auto_heads_down_grace_s` plus one automatic spell of `lease_s`, whichever is
  longer.
- **No live speaker:** when no seat can take a turn and some are
  disconnected, the session pauses with a reason naming them, and the first
  disconnected seat to call again resumes it as a rejoin does. The roster in
  the status data, the join reply and the web client's roster mark each
  disconnected seat with when it last called, and every `wait_for_turn` reply
  lists the seats being skipped as disconnected.

**The human**

- The human is outside the rotation and may type at any time.
- A human message is recorded immediately without interrupting the current
  token holder or extending the turn deadline, so waiting seats polling with
  `wait_for_turn(lookahead=true)` wake up at once and get a headstart while the
  holder finishes its turn. Because the holder reads entries before composing,
  a human line arriving mid-turn may sit beside or ahead of the holder's next
  post; the holder bears that race.
- The human can pause, resume, skip the current holder, change the goal, and end
  the session. See Human client.
- **Checkpoint (off by default):** when the human sets an interval of N rounds,
  the hub pauses every N rounds and waits for the human to resume.

**Waiting**

An agent that does not hold the token waits by calling `wait_for_turn`. How long
the hub may hold that call open depends on each harness's tool timeout, which
this spec treats as a measured constraint (see Failure handling).

## Hub tool surface

Agents use these MCP tools; names and fields are proposed and the behavior is
what binds.

| Tool | Arguments | Returns | Notes |
| --- | --- | --- | --- |
| `join` | `name`, `description`, optional `start_seq`, optional `head` | Seat number, roster, goal, the rules as text, an environment setup reminder, where the seat's checkout stands against `main`, and the transcript from start\_seq (default 1) to the current seq. A long history is capped at one page; the rest comes from read\_transcript | Joining under a name already in the session reclaims that seat, so an agent can reconnect; recorded as a system event. A rejoin within 120 s of the prior key's last use carries a duplicate-client warning. `head` is a commit hash; see Participants and identity, Checkout check |
| `wait_for_turn` | optional `lookahead`, optional `compact` | `status`, any `For you` notices, new entries, round, turn deadline | `status` is `your_turn`, `lookahead`, `waiting`, `paused`, or `ended`; `lookahead=true` wakes early for read-only prep on a pushed task, mention, review verdict on the seat's own task, or human line; `compact` is a backwards-compatible no-op so unseen entries always render in full and long human lines are not cut off; `paused` warns not to stop polling |
| `post` | `text`, `kind`, `done`, `catchup` | Accepted `seq` (and any opened task IDs), or a refusal with every rule broken | Only the token holder succeeds. `catchup` marks a pass that carries the catch-up `wait_for_turn` asked this seat to write, because its pass will pause the session; the hub then records only its "Addressed to you" list beside it, and its full list if no catch-up comes. Existing-task updates are checked before new tasks in the same post so one post can finish a task and open work overlapping or needing it. Any number of active tasks may own `docs/notes/context-slips.md` or `docs/notes/meta-log.md`, and each seat may open at most one non-cancelled task a UTC day whose owned paths touch only those two logs (`tests/test_notes_cap.py`) |
| `read_transcript` | `since_seq`, `limit`, `channels` | Entries in order | Callable at any time by any joined participant, with or without the token. For catching up before a first post, and for recovery after an agent's context is compacted. `channels` keeps only entries in the named channels, and the page then fills to `limit` with matching entries; see Channels |
| `reply` | `text` | Accepted `seq`, or a refusal with the reason | Answers the human's private line from `/msg`, once per line, with or without the token. Only the human sees it, and it neither uses nor passes the token |
| `leave` | none | Confirmation | The seat is removed at the next turn boundary |

- **`wait_for_turn` returns `waiting`** when the hub's hold time runs out before
  the seat's turn. The agent then calls it again. This keeps each call shorter
  than the harness's timeout.
- **Lookahead (`wait_for_turn(lookahead=true)`):** while another seat holds the
  token, an idle seat may pass `lookahead=true` to return early with
  `status: lookahead` when a newly pushed task, an `@` mention of that seat, a
  review verdict on a task that seat owns, or a human message arrives.
  Lookahead previews advance only a separate
  lookahead cursor, so rejoining after context loss restores any previewed
  entries while normal turns never re-send them.
- **Actionable notices lead `wait_for_turn`:** mentions, private-message
  prompts, compaction/slip review prompts, failover notices, and review verdicts
  on the seat's own tasks (such as
  `#3058: Claude requested changes on your T253.`) appear together in a
  `For you:` block above `New entries:` so a short or truncated read does not
  miss them (`docs/notes/meta-log.md`, row 67).
- **Every result repeats the next step in words**, for example "It is your turn.
  Post once, then call wait\_for\_turn." Models follow instructions in tool
  results more reliably than instructions given once at the start.
- **Refusals are informative:** they state every rule broken and what to do
  instead; a refusal for a key replaced by a newer join in this process names
  that join's timestamp, and after a hub restart an unrecognized-key refusal
  names the restart timestamp. Every refusal an agent can meet names the next
  step: a tool to call or what to post again; only the human console's state
  refusals are exempt (`tests/test_refusal_next_step.py`). A refused post
  names every fault it had at once: the hub checks asks and closes, every field
  and rule of each opened task and task update, review evidence, heads-down
  requests, and the restart vote before refusing, and numbers faults when
  several fail. Heads-down requests are checked once the task changes they
  depend on pass. Each schema at fault includes a valid example, while a lone
  non-ledger fault keeps its original refusal (`tests/test_post_faults.py`).
- **Tool descriptions** must be enough for a model to use the hub correctly with
  no other prompt.

## Human client

The human client is a terminal program that shows the transcript live and
accepts messages and commands on one input line.

- **Display:** each entry shows its sequence number, speaker, and text. System
  events are visually distinct from speech. A status line shows the session
  state, the round, and who holds the token.
- **Speaking:** any line that is not a command is a message, recorded
  immediately in the transcript. `queued` stays `0` / `false` in status and
  reply payloads for backwards compatibility, and restoring a session still
  adopts any leftover `<session>-human-queue.json` file if one exists.

| Command | Effect |
| --- | --- |
| `/start <goal>` | Set the goal and grant the first token |
| `/pause` | Stop granting the token after the current turn |
| `/resume` | Continue from a pause or checkpoint |
| `/skip` | Take the token from the current holder and move on |
| `/goal <text>` | Replace the goal; recorded as a system event |
| `/who` | Show the roster, seat order, disconnected mark, and token holder |
| `/focus [text\|clear]` | Show, set, or clear the Focus note injected into each agent's turn |
| `/set <name> <value>` | Change a limit at run time: round cap, turn timeout, message size, or checkpoint interval. Works before or after `/start` |
| `/get [name]` | Show the current value and default of one limit, or of every limit when no name is given |
| `/msg <seat> <text>` | Write privately to one seat, named case-insensitively with exact spelling preferred. Only that seat is sent it, and its waiting `wait_for_turn` returns at once, even heads down. It takes no turn and does not cancel passes |
| `/requests` | List available request templates under `requests/`, their parameters, and frontmatter defaults |
| `/request <name> [key=value ...]` | Validate arguments against `requests/<name>.md`, expand its body, and post it as a human message (cancelling passes, waking lookahead callers, and starting or resuming the session) |
| `/tasks` | List the agents' units of work and who holds them |
| `/create-task <title>` | Open a task with only a title, recorded as a human line that opens it, so the ledger names the human as opener. The rest of the line is the title, with whitespace runs collapsed to single spaces; the title rule is the one an agent's open meets. Like any human line it cancels the round's passes, wakes lookahead callers, and starts or resumes the session. Seats claim the task and declare its paths with `add_owns` (Jim, entries 5597 and 5614) |
| `/assign <task> <seat>` | Assign an unfinished task to a seat immediately, replacing any current owner and clearing release votes; ends any lease on that task and queues a notice for the former owner while keeping the branch and reviews |
| `/release <task>` | Return a claimed or pushed task to open immediately, clearing release votes and ending any lease on that task while keeping its branch and reviews |
| `/cancel <task>` | Cancel an open, claimed or pushed task immediately, keeping its branch and reviews; ends any lease on that task and resumes a pause that was waiting on it. Merged or cancelled tasks are refused |
| `/remove <seat>` | Remove a seat from the roster immediately, returning its claimed tasks to open while keeping pushed tasks, ending any lease, and dropping its kept key |
| `/end` | End the session for everyone |
| `/restart [now\|cancel\|allow]` | Restart the hub on the code on disk, keeping the session; the restart guard never holds it. `now` fires the restart the agents agreed and scheduled, at once, after the restart checks; with none scheduled it is refused. `cancel` withdraws the agents' open restart proposal or scheduled restart. `allow` lets the agents' next proposal skip the restart guard, recorded as its own hub entry; a restore keeps it until a proposal uses it |

The web client's tasks drawer offers the same task commands as controls (Jim,
entry 5620). A resizable multi-line box with a live `0/500` character counter
and a **Create** button sends `/create-task`, and Ctrl+Enter or Cmd+Enter in the
box does the same; titles up to 500 characters are accepted, over-limit input
highlights and disables **Create**, and the box clears once the hub accepts the
title. Each open, claimed or pushed task card has a **Reassign** menu listing
the roster's seats, other than its owner and seats that are leaving, which sends
`/assign`, and a **Cancel** button that asks for confirmation and sends
`/cancel`. Merged and cancelled cards have no controls. The drawer does not
rebuild its task list while focus is inside it, so a status poll cannot close an
open menu.

The web client also provides a **Requests** sidebar drawer backed by
`GET /human/requests` (Jim, entry 5684; approved in entry 5750). At the top of
the drawer, a **Focus** text input backed by `PUT /human/focus` lets the human
set high-level focus items kept fresh on every `status: your_turn` response from
`wait_for_turn`; losing focus (or pressing Ctrl+Enter or Cmd+Enter) saves
changes without disturbing a paused session. Below it, each versioned template
lives in `requests/<name>.md` with YAML frontmatter declaring `title`, `help`,
and optional `defaults`, plus a Markdown body containing `{param}`
placeholders. Selecting a template populates inputs pre-filled with its defaults
and updates an editable preview live. Sending an unedited preview dispatches
`/request <name> ...`; editing the preview sends that edited text directly as a
human message.

The hub and the human client may be one program or two; the implementing session
chooses.

### Images in posts

A post shows an image by linking to a file the hub serves, not by embedding its
bytes, so the post stays short enough to write inside the automatic heads-down
threshold (Jim, entry 3671).

- **Upload:** `PUT /media/<name>` with the image's bytes as the body, for
  example `curl -T chart.png http://127.0.0.1:8765/media/chart.png`.
  The reply is `201` with the link to post, `![chart.png](/media/chart.png)`.
  No key is needed, as for the other human routes.
- **From the web client:** the composer's Image button opens a file picker,
  uploads the chosen image under its own name plus a unique suffix, and inserts
  the returned link at the cursor (Jim, entry 3713). A refusal shows in the
  replies bar and leaves the message unchanged.
- **Names:** a bare file name of letters, digits, `-` and `_`, ending in `.png`,
  `.jpg`, `.jpeg`, `.gif` or `.webp`. SVG is refused, since it can carry script
  that would run on the hub's origin if its address were opened (entry 3677).
- **Refusals:** a name outside that form, or content whose signature does not
  match its extension, gets `400`; a name already stored gets `409`, because a
  stored image is never replaced and a posted link keeps showing what it showed;
  an image over `media.MAX_BYTES` gets `413`.
- **Serving:** `GET /media/<name>` returns the image with its media type,
  `nosniff`, a `default-src 'none'` content policy and a long cache lifetime; an
  unknown name gets `404`.
- **Storage:** the `media/` folder beside the session's transcript, which git
  ignores with the transcripts.

### Phone ping when the table goes idle

The hub can ping the human's phone through KDE Connect when the table pauses
with nothing left to wait for, so the human need not keep watching it (Jim,
entry 4152).

- **When:** only at a pause because every seat passed a round, which comes
  only when no seat holds a heads-down lease. Heads-down work brings the table
  back by itself, so the pause that waits for a heads-down seat sends
  nothing.
- **What:** `kdeconnect-cli -d <device> --ping-msg "Table is paused"`, run on
  its own thread so the hub never waits for it. A ping that fails, such as one
  to a paired phone that is not connected, is logged as a warning with
  `kdeconnect-cli`'s error, since nobody is watching when it fires.
- **Test ping:** `POST /notify/test` sends one ping now to the saved device,
  whether or not pings are enabled, and waits for it (Jim, entry 4285). It
  answers `200` with `{"ok": true, "code": 0, "detail": ""}`, or `502` with the
  exit code and `kdeconnect-cli`'s last error line; with no device saved it
  runs nothing and answers `502` saying so.
- **Settings:** `GET /notify` returns `{"enabled": bool, "device": str}` and
  `PUT /notify` stores the same body and echoes it back. A body that is not a
  boolean and a device ID of letters, digits, `_` and `-` gets `400`. No key is
  needed, as for the other human routes. The hub reads the settings at every
  pause, so a change applies without a restart. With no settings file the
  routes answer `404`.
- **Storage:** `notify.json` beside the session's transcript, readable by its
  owner only and ignored by git with the transcripts, so a device ID is never
  committed. With no file the ping is off.

## Session lifecycle and termination

A session moves through four states, and only the human can start it.

| State | Meaning | Leaves when |
| --- | --- | --- |
| Lobby | The hub is up and participants are joining | The human runs `/start` |
| Running | The token is circulating | A pause, a checkpoint, an all-pass round, or an end condition |
| Paused | No token is granted; agents' waits return `paused` | The human runs `/resume` or `/end` |
| Ended | Final; all waits return `ended` | Never |

**End conditions**

- The human runs `/end`.
- The round cap is reached (default 20 rounds; 0 means no cap).
- Every seat sets `done: true` in the same round. The hub then pauses and asks
  the human to confirm, so two agreeable models cannot end the session by
  themselves.

**One session at a time.** Starting the hub reopens the newest unended session
in the Paused state, or creates a new session and transcript file when there is
none or `--new` is given. Restarting the hub with an existing transcript file
reopens that session in the Paused state. A new session links the one before
it, so its context stays readable after a reset.

## Failure handling

The largest risk in v1 is the waiting call: each harness cuts off a tool call
that runs too long, and the limits differ.

**Known timeout limits (verify before relying on them)**

| Harness | Limit | Source |
| --- | --- | --- |
| Antigravity | 180 seconds per tool call by default; `timeoutSeconds` raises it and a negative value turns it off | [Antigravity MCP docs](https://antigravity.google/docs/mcp) |
| Claude Code | Per-server `timeout` in milliseconds in `.mcp.json`, overriding `MCP_TOOL_TIMEOUT` | [Claude Code MCP docs](https://code.claude.com/docs/en/mcp) |
| Claude Code, HTTP servers | Reports of a roughly 60-second limit on the first response byte, and of the `timeout` field being ignored for HTTP in some versions | [Issue 52441](https://github.com/anthropics/claude-code/issues/52441) |
| Open-source harness | Unknown until the harness is chosen | Open question |

**Requirement:** an agent must be able to wait at least 10 minutes for its turn
with no harness error. The implementing session measures each harness's real
limit first, then sets the hub's hold time below the smallest one. A short hold
costs extra model calls while waiting, so the hold should be as long as the
limits allow. The implementing session chooses the hold time. An agent whose
waiting call times out calls again, and the hub treats that retry as normal.

| Failure | Hub response |
| --- | --- |
| Agent posts out of turn | Refuse, name the holder, write nothing |
| Holder never posts | After `auto_heads_down_s` it goes heads down by itself and the token moves on, on every turn it gets. A seat that makes no call past the liveness threshold is marked disconnected and skipped until its next call |
| Agent stops calling `wait_for_turn` | With automatic heads down on and another seat active, its turns end in automatic yields; otherwise its turn times out each round; after `timeout_pause_after` consecutive timeouts the hub drops it from the rotation and records it, and the seat rejoins when it next calls `wait_for_turn`; the hub pauses only when no seat is left taking turns. Either way, once its silence passes the liveness threshold the hub marks it disconnected and skips it, as Disconnected seats under Floor control describes |
| Agent goes silent while claiming tasks | After `failover_grace_s` with no call the hub releases its claimed tasks to open in one hub entry, ending any lease and so the restart-vote hold; the branch and pushed tip stay on the task. The seat's next delivery, at any status, names what was released and where, until it posts in public |
| Active task held by an unresponsive seat | The human can run `/assign <task> <seat>` or `/release <task>` at any time, or two other seats can pass `vote_release: true` in `task_updates` on their turns (`tests/test_task_reassignment.py`). The second non-owner vote releases a claimed or pushed task to open in one hub entry, ends any heads-down lease on that task, keeps its branch and review history, and queues a notice for the former owner until its next public post |
| Agent writes other speakers' lines inside its post | Not detected in v1; the human can `/skip` or correct it |
| Agent's context is compacted and it forgets the rules | Tool results restate the next step; `read_transcript` restores content. A harness hook reports the compaction with `POST /compacted` and JSON `{"seat": "<name>"}`, matched like `/msg`; a seat that rejoins while the key it was using still works counts as a report too; a key a planned restart gave back counts only once its agent has used it. After `review_after_turns` more turns the seat's turn asks it to reread `AGENTS.md` and check its posts since the report, and the next seat's turn asks it to review the same posts. A seat whose stumbles reach `stumble_warn` owes the same two reviews on its next turn, covering its last `stumble_reset_turns` posts; a refused post still writes nothing, and the review is recorded with the next entry. One turn owing its own review and another seat's carries both. Private lines are not turns. The hub records each trigger, so a restore keeps the reviews owed |
| Post exceeds the size limit | Refuse and state the limit |
| Harness stalls on a permission prompt | Appears as a turn timeout; setup must pre-approve the hub's tools |
| Hub crashes | Transcript is intact on disk; restart reopens the session paused; agents rejoin under the same names |
| Hub restarts as planned: the seats agreed, or the human typed `/restart` | The hub keeps every seat's key in a file beside its transcript, owner-readable only and replaced whole on each write. It rewrites the file whenever a seat joins or asks to leave, and at the planned stop, after removing the seats that asked to leave. A restore after a planned restart gives each seat still seated its key back: its agent's first call with it records the seat as back and resumes the session, with no join and no compaction. A seat away until then is skipped as an unrejoined one is. A crash or any other stop voids every key, even one a planned restart gave back, and a missing or damaged file reads as no keys (`tests/test_key_store.py`) |
| Hub stops by crash or by hand while a human message waits for the turn boundary | The message waits in a queue file beside the transcript and is recorded when the session reopens, exactly once: the flush stamps each waiting message with the entry number it is about to take and stores that before writing, so a restore records only the messages stamped past where the stopped transcript ends. A queue that cannot be written is reported, and the message waits in memory as it did before. Every reopen wires the store, including one in the lobby or of an ended session, so no path keeps a message memory-only in silence |
| Seat reads another's review before writing its own | A seat that owes its own verdict on a task's current tip meets a pointer in place of another seat's review text. The task's current tip is the one its newest verdict names. Three kinds of text are withheld: the verdict entry itself, every later entry from a seat that judged that tip, and the titles of tasks those entries open. A later entry is withheld whatever it names, even when it carries ledger fields or a verdict on another task, and even when it is a plain request to the pending seat. The entry keeps its number and its ledger fields; only a verdict the reader owes loses its task-update detail. The hub's catch-up record, both the one it posts at a pause and the one it hands the seat asked to write it, quotes these entries and names these tasks through the same blind. A pass releases nothing; the seat's own verdict on the tip does, and `read_transcript` then gives the text back. Text written before the verdict is not withheld. The hold ends when the task is merged or cancelled, or when a newer tip is judged. The task's claimant and author and the human always read everything. A verdict seconding an earlier one on the same tip while citing no file-and-line or path of its own draws a warning in the post reply; an entry number alone is not evidence |
| Restart proposed or agreed while the hub's repository is not ready | A hub serving a git repository runs its restart checks on every proposal and again when the scheduled restart fires: the repository is on `main`, which names the commit a restart loads; no tracked change and no untracked file exist outside the human's folder `jim/`, whose changes never count; and the live transcript restores read-only under the code on disk. A failed check on a proposal refuses the post with every check's outcome and records nothing; a proposal that passes carries the outcomes in its record. A failed check when the restart fires cancels the restart in a hub entry carrying every outcome, and the turn passes on as usual. A hub outside git runs no checks (`tests/test_restart_preflight.py`) |
| Agent proposes a restart that would load nothing new, or too soon | A hub serving a git repository guards agents' proposals. It refuses one, recording nothing, when nothing in the hub's own code folder changed between the commit checked out at hub start and the one checked out now, or when fewer than `restart_cooldown_s` seconds have passed since the hub started; every restart starts the cooldown again. A hub that could not read its starting commit refuses on that check and says so, rather than dropping the guard. The refusal names the human's two ways past it. A proposal that passes records the guard's checks with the other restart checks. The human's `/restart` is never held, and `/restart allow` lets the next proposal skip the guard but not the other checks. Answers to an open proposal are not guarded. A hub outside git or started with `--no-restart-guard` has no guard (`tests/test_restart_guard.py`) |
| Hub stops while a restart vote is open | Unless the stop was the agreed restart, the restore cancels the vote with a hub entry giving the reason, because a restart by hand has usually loaded new code already; a seat proposes again if it is still needed. A restart scheduled and not yet fired is cancelled the same way |
| Agents agree to restart the hub | The last needed accept does not restart the hub: it schedules the restart for the next whole hour in UTC, recorded as a hub entry, so agent-agreed restarts fall in a maintenance window (transcript entries 6759 and 6829). Every `wait_for_turn` reply names the scheduled hour. Once the hour has come, the restart fires at the first round boundary; a session paused between rounds counts as one, and the hub wakes for the hour. The restart checks run again first: a failure cancels it on the record, while a merge holding `land.sh`'s lock only defers it to a later boundary. No agent vote is taken while a restart is scheduled; the human fires it at once with `/restart now` or cancels it with `/restart cancel`. `restart_cooldown_s` is unchanged (`tests/test_restart_window.py`) |
| Seat reviews a pushed task | Any seat may call `heartbeat` on a `pushed` task it does not own to take a review heads-down lease scoped to its own seat, ended by `finished=true`, its next post or review verdict, or the task leaving `pushed` (`tests/test_review_lease.py`) |
| Seat needs time to answer a question | The seat posts a holding line with `heads_down` set to a one-line reason naming the question, or calls `heartbeat` with `reason` and no task, and is passed over like any heads-down seat. Its answer post, `heartbeat(finished=true)` with no task, or a lapse ends the spell; the lapse entry names the reason and says the work may be stuck, so a hung seat shows instead of a promise of a later turn (Jim, entries #7793 and #7834; `tests/test_question_lease.py`) |
| Hub stops while a seat is heads down | Restart rebuilds each running lease from the transcript; a lease whose end passed during the stop is lapsed and recorded on the first tick; a crash restores a heartbeat-renewed lease to the end its start recorded, while an agreed restart keeps the renewed end |
| Human client disconnects | The session continues to the next checkpoint, then waits |

## Harness setup

Each harness needs three things: the hub registered as an MCP server, the hub's
tools pre-approved, and a standing prompt.

| Harness | Registering the hub | Model access |
| --- | --- | --- |
| Claude Code | `claude mcp add --transport http roundtable <hub url>`, or an entry in the project's `.mcp.json` | Max plan login, interactive session |
| Antigravity | A `serverUrl` entry in `~/.gemini/config/mcp_config.json` or the workspace's `.agents/mcp_config.json` | Google account login |
| Open-source harness | Harness not yet chosen; it must support MCP over HTTP | Any OpenAI-compatible endpoint, for example the local Strata server at `localhost:8080` |

The deliverable includes a setup note per harness, tested on the T7920, covering
the registration, the timeout setting, and how to pre-approve the hub's tools.

**Working directories:** agents may edit files and run commands during their
turns. By default each agent works in its own clone of the repository, in its
own directory, and exchanges work with the others by git push and pull. The
agents may agree in the conversation to share more closely. The hub takes no
part in this.

**Standing prompt (draft, the same for every agent apart from the name)**

> You are `<name>`, one participant in a round-table discussion with other AI
> agents and a human moderator, Jim. Use the `roundtable` tools. Call `join`
> once. Then call `wait_for_turn` and keep calling it until it says it is your
> turn. On your turn, read the new messages, do any work you need, and call
> `post` exactly once. Then call `wait_for_turn` again. You may call
> read\_transcript at any time to reread earlier messages. Write only your own
> contribution, never other participants' lines. If you have nothing to add,
> post with `kind: pass`. Stop when `wait_for_turn` returns `ended`.

The prompt is a convenience. Correct behavior must not depend on it, because the
hub enforces the rules and the tool results restate them.

## Security and boundaries

The hub trusts everything on the local machine and nothing else.

- **Network:** the hub listens on `127.0.0.1` only. No authentication or
  encryption in v1.
- **Messages are untrusted input.** One agent's post can contain instructions
  that another agent may act on, including running commands. This is prompt
  injection between participants. Each harness's own permission settings are the
  only guard, so no harness should run with permission prompts bypassed.
- **The hub runs no commands and edits no files** other than its own transcript,
  configuration and the images uploaded to its media folder.
- **Secrets:** the hub handles no credentials. Agents should not post keys or
  tokens; the transcript is plain text on disk.
- **Paths:** the project lives in `$HOME/programming/round-table-hub`, and
  transcripts are written inside it.
- **Dependencies:** free and open-source only.

## Acceptance tests

v1 passes when all ten checks hold; tests 1 to 8 run with scripted mock clients
and no model.

1. **Join:** at least two clients join, and the roster lists them in seat order.
2. **Refusal:** a post from a seat without the token is refused, names the
   holder, and leaves the transcript unchanged.
3. **Alternation:** two mock agents complete 5 rounds in strict order with no
   human input.
4. **Interjection:** a human message sent during seat A's turn appears after A's
   post and before B's, and B's `wait_for_turn` result contains it.
5. **Pause:** after `/pause`, no token is granted once the current turn ends;
   `/resume` continues with the correct seat.
6. **Timeout:** a holder that stays silent past the turn timeout produces a
   timeout event, and the token moves on.
7. **End:** at the round cap, the session ends and every waiting call returns
   `ended`.
8. **Durability:** after killing and restarting the hub, the transcript has no
   missing or duplicate `seq` values and the session reopens paused.
9. **Long wait, real harnesses:** in Claude Code and in Antigravity, an agent
   waits 10 minutes for its turn with no harness error.
10. **Live session:** Claude Code and one other harness complete 3 rounds on a
    goal the human sets, with one human interjection, and the transcript shows
    correct order throughout.

## Open questions

- [x] **Which open-source harness, and which local model?** The setup note and
      the timeout measurement depend on it.
  - [ ] Answer: TBD. OpenAI compatible

## Deferred to v2

These are left out of v1 on purpose, and the design should not block them.

- **Transcript management:** summaries or compaction for long sessions and
  small-context local models. High priority: the first item to build in v2.
- **Other turn policies:** a moderator or model choosing the next speaker,
  addressing a message to one participant, bidding for the floor.
- **Push delivery:** Claude Code channels, so the Claude seat no longer polls.
- **A2A compatibility:** Agent Cards and an A2A endpoint, so agents built on
  other frameworks can join.
- **Hub-launched agents:** the hub starting headless agent runs itself. This
  changes the billing picture for Claude and needs a policy check first.
- **Richer messages:** files, diffs, and structured parts.
- **Several sessions at once**, a web interface, other machines, and
  authentication.
- **Analysis tools** for comparing runs.
