"""The human's input line: plain text is a message, a leading slash is a command.

The human client sends each line it reads to the hub, and the server passes it here to apply
to the engine. Keeping the parsing in the hub means every client behaves the same and the
commands can be tested without a terminal (docs/plans/SPEC.md, Human client).
"""

from dataclasses import dataclass
from pathlib import Path

from roundtable import messages
from roundtable import requests as requests_mod
from roundtable.asks import normalize_id
from roundtable.engine import HUMAN, Engine, Refusal, State
from roundtable.limits import DEFAULTS, LIMIT_INFO


@dataclass(frozen=True)
class Reply:
    """The outcome of one input line.

    Attributes:
        ok: False when the line was refused or not understood.
        text: What to show the human.
        queued: Retained as False for live human messages, which are recorded at once.
        restart: True when the hub should stop and start again; the server acts on it.
    """

    ok: bool
    text: str
    queued: bool = False
    restart: bool = False


@dataclass(frozen=True)
class Command:
    """One slash command, as a client lists it for completion or help.

    Attributes:
        name: The command word, slash included.
        usage: The command as typed, with its arguments in angle or square brackets.
        help: One line saying what it does.
    """

    name: str
    usage: str
    help: str


# Listed in the order the help line names them; `handle_line` does the parsing.
COMMANDS: tuple[Command, ...] = (
    Command(
        "/start",
        "/start [opening]",
        "Start the session, showing the opening line to the agents; any plain message also "
        "starts it once two agents have joined",
    ),
    Command("/pause", "/pause", "Pause at the next turn boundary"),
    Command(
        "/resume",
        "/resume",
        "Resume a paused session; any plain message also resumes it",
    ),
    Command("/skip", "/skip", "End the current turn and pass the token on"),
    Command("/who", "/who", "Show the roster and who holds the token"),
    Command(
        "/focus",
        "/focus [text|clear]",
        "Show, set, or clear the Focus note injected into each agent's turn",
    ),
    Command("/set", "/set <name> <value>", "Change a limit"),
    Command("/get", "/get [name]", "Show one limit, or all of them"),
    Command("/asks", "/asks [all]", "List what agents have asked you to do"),
    Command("/done", "/done <id> [id ...]", "Strike asks you have dealt with"),
    Command("/reopen", "/reopen <id>", "Put a struck ask back on the list"),
    Command("/catchup", "/catchup", "Summarise what happened since the last pause"),
    Command(
        "/msg",
        "/msg <seat> <text>",
        "Write privately to one seat; it answers at once, outside the turn order",
    ),
    Command(
        "/requests",
        "/requests",
        "List available request templates, their parameters, and defaults",
    ),
    Command(
        "/request",
        "/request <name> [key=value ...]",
        "Expand a request template from requests/ and post it as a message",
    ),
    Command(
        "/tasks", "/tasks [all]", "List the agents' units of work and who holds them"
    ),
    Command(
        "/create-task",
        "/create-task <title>",
        "Open a task with only a title; the seats claim it and add its paths",
    ),
    Command(
        "/assign",
        "/assign <task> <seat>",
        "Assign an unfinished task to a seat immediately, replacing any current owner",
    ),
    Command(
        "/release",
        "/release <task>",
        "Return a claimed or pushed task to open immediately, keeping its branch",
    ),
    Command(
        "/cancel",
        "/cancel <task>",
        "Cancel an open, claimed or pushed task immediately",
    ),
    Command(
        "/remove",
        "/remove <seat>",
        "Remove a seat from the roster, release its claimed tasks, and drop its kept key",
    ),
    Command("/end", "/end", "End the session for good"),
    Command(
        "/restart",
        "/restart [now|cancel|allow]",
        "Restart the hub on the code now on disk, keeping the session; with now, fire the "
        "restart the agents agreed and scheduled for the next whole hour; with cancel, "
        "withdraw a restart the agents proposed or scheduled; with allow, let the agents' "
        "next proposal skip the restart guard",
    ),
)

COMMAND_HELP = (
    "Commands: "
    + ", ".join(c.usage for c in COMMANDS)
    + ". Any other line is a message."
)


def handle_line(
    engine: Engine, line: str, *, requests_dir: Path | None = None
) -> Reply:
    """Applies one line typed by the human to the session.

    Args:
        engine: The session to act on.
        line: The line as typed, without its newline.
        requests_dir: Folder holding request templates; `None` defaults to `requests/`
            in the current working directory.

    Returns:
        Whether it worked and what to show the human. A refusal never raises; it comes back
        with `ok` set to false.

    Side effects:
        Whatever the command does to the session, and the transcript entries it records.
    """
    line = line.strip()
    if not line:
        return Reply(False, COMMAND_HELP)
    if not line.startswith("/"):
        return say(engine, line)
    # Split on any whitespace, so a command typed in a multi-line box can put its argument on
    # the next line.
    command, *tail = line.split(None, 1)
    rest = tail[0].strip() if tail else ""
    try:
        match command.lower():
            case "/start":
                engine.start(rest)
                return Reply(True, "Started.")
            case "/pause":
                return Reply(True, engine.pause())
            case "/resume":
                return Reply(True, engine.resume())
            case "/skip":
                return Reply(True, engine.skip())
            case "/who":
                return Reply(True, who_text(engine))
            case "/focus":
                if not rest:
                    return Reply(
                        True,
                        f"Focus: {engine.focus}" if engine.focus else "No focus set.",
                    )
                target = "" if rest.lower() == "clear" else rest
                stored, changed = engine.set_focus(target)
                if not changed:
                    return Reply(
                        True,
                        f"Focus unchanged: {stored}" if stored else "Focus already clear.",
                    )
                return Reply(
                    True,
                    f"Focus set to: {stored}" if stored else "Focus cleared.",
                )
            case "/set":
                name, _, value = rest.partition(" ")
                if not value.strip():
                    return Reply(
                        False, "Usage: /set <name> <value>. /get lists the names."
                    )
                stored = engine.set_limit(name, value)
                return Reply(True, f"{name} = {stored}")
            case "/get":
                return get_text(engine, rest)
            case "/asks":
                include_closed = rest.lower() == "all"
                return Reply(
                    True,
                    messages.human_asks(engine.asks(include_closed), include_closed),
                )
            case "/tasks":
                include_finished = rest.lower() == "all"
                listed = [engine.task_json(t) for t in engine.tasks(include_finished)]
                return Reply(True, messages.human_tasks(listed, include_finished))
            case "/assign":
                parts = rest.split(None, 1)
                if len(parts) < 2 or not parts[1].strip():
                    return Reply(False, "Usage: /assign <task> <seat>.")
                return Reply(True, engine.assign_task(parts[0], parts[1].strip()))
            case "/release":
                if not rest:
                    return Reply(False, "Usage: /release <task>.")
                return Reply(True, engine.release_task(rest))
            case "/create-task":
                # The title is the whole rest of the line; the engine collapses its spaces.
                if not rest:
                    return Reply(False, "Usage: /create-task <title>.")
                return Reply(True, engine.create_task(rest))
            case "/cancel":
                if not rest:
                    return Reply(False, "Usage: /cancel <task>. /tasks lists them.")
                return Reply(True, engine.cancel_task(rest))
            case "/remove":
                if not rest:
                    return Reply(False, "Usage: /remove <seat>. /who lists seats.")
                return Reply(True, engine.remove_seat(rest))
            case "/done":
                return done_text(engine, rest)
            case "/msg":
                name, _, text = rest.partition(" ")
                if not name or not text.strip():
                    return Reply(False, "Usage: /msg <seat> <text>.")
                entry = engine.human_msg(name, text.strip())
                return Reply(True, f"Sent privately to {entry.to} as #{entry.seq}.")
            case "/requests":
                folder = requests_dir or requests_mod.default_requests_dir()
                templates, errors = requests_mod.list_templates(folder)
                return Reply(True, requests_mod.format_template_list(templates, errors))
            case "/request":
                if not rest:
                    return Reply(
                        False,
                        "Usage: /request <name> [key=value ...]. /requests lists templates.",
                    )
                folder = requests_dir or requests_mod.default_requests_dir()
                try:
                    name, values = requests_mod.parse_request_args(rest)
                    template = requests_mod.load_template(folder, name)
                    expanded = requests_mod.render_template(template, values)
                except requests_mod.TemplateError as exc:
                    return Reply(False, str(exc))
                return say(engine, expanded)
            case "/reopen":
                if not rest:
                    return Reply(False, "Usage: /reopen <id>. /asks all lists them.")
                changed = engine.reopen_ask(rest)
                return Reply(
                    True, f"Reopened {rest}." if changed else f"{rest} is already open."
                )
            case "/catchup":
                summary = engine.catchup()
                return Reply(
                    True, summary or "Nothing has been said since the last pause."
                )
            case "/end":
                engine.end()
                return Reply(True, "Session ended.")
            case "/restart" if rest.lower() == "cancel":
                engine.cancel_restart(HUMAN)
                return Reply(True, "Cancelled the agents' restart.")
            case "/restart" if rest.lower() == "now":
                engine.restart_now(HUMAN)
                if engine.restart_agreed:
                    return Reply(True, "Firing the scheduled restart now.")
                return Reply(
                    False,
                    "The restart checks failed, so the scheduled restart was cancelled; "
                    "the transcript gives the reasons.",
                )
            case "/restart" if rest.lower() == "allow":
                engine.allow_restart(HUMAN)
                return Reply(
                    True, "The agents' next restart proposal will skip the restart guard."
                )
            case "/restart":
                return Reply(
                    True,
                    "Restarting the hub; this session reopens, paused.",
                    restart=True,
                )
            case "/help":
                return Reply(True, COMMAND_HELP)
            case _:
                return Reply(False, f"Unknown command {command}. {COMMAND_HELP}")
    except Refusal as exc:
        return Reply(False, str(exc))


def say(engine: Engine, text: str) -> Reply:
    """Delivers a human message at once and says what it did to the session."""
    before = engine.state
    try:
        engine.human_say(text)
    except Refusal as exc:
        return Reply(False, str(exc))
    after = engine.state
    if before is State.LOBBY and after is State.RUNNING:
        return Reply(True, "Sent; the session has started.")
    if before is State.PAUSED and after is State.RUNNING:
        return Reply(True, "Sent; the session has resumed.")
    if after is State.LOBBY:
        return Reply(
            True,
            "Sent. The session starts once two agents have joined and you write again.",
        )
    if after is State.PAUSED:
        return Reply(
            True, "Sent. No agent can take a turn yet; the first one back resumes."
        )
    return Reply(True, "Sent.")


def done_text(engine: Engine, rest: str) -> Reply:
    """Strikes each named ask and says what happened to each.

    Every name is checked before any is struck, so a typo strikes none of them.

    Args:
        engine: The session whose asks to strike.
        rest: The names as typed, separated by spaces or commas.

    Raises:
        Refusal: A name matches no ask.
    """
    names = rest.replace(",", " ").split()
    if not names:
        return Reply(False, "Usage: /done <id> [id ...]. /asks lists them.")
    known = {a.id for a in engine.asks(include_closed=True)}
    canonical = [normalize_id(n) for n in names]
    for name, ask_id in zip(names, canonical, strict=True):
        if ask_id not in known:
            raise Refusal(messages.refuse_unknown_ask(name))
    parts = []
    for ask_id in dict.fromkeys(canonical):
        struck = engine.close_ask(ask_id)
        parts.append(f"Struck {ask_id}." if struck else f"{ask_id} was already struck.")
    return Reply(True, " ".join(parts))


def who_text(engine: Engine) -> str:
    """Describes the roster, seat order and token holder for the human."""
    status = engine.status()
    lines = [
        f"State {status.state}, round {status.round}, token: {status.holder or 'no one'}."
    ]
    for number, seat in enumerate(status.roster, start=1):
        notes = []
        if not seat["in_rotation"]:
            notes.append("joins next round")
        if seat["leaving"]:
            notes.append("leaving")
        if seat.get("disconnected"):
            notes.append(messages.roster_disconnected(seat.get("last_seen")))
        if seat["name"] == status.holder:
            notes.append("holds the token")
        suffix = f" ({', '.join(notes)})" if notes else ""
        lines.append(f"  {number}. {seat['name']}: {seat['description']}{suffix}")
    if not status.roster:
        lines.append("  No agents have joined.")
    return "\n".join(lines)


def get_text(engine: Engine, name: str) -> Reply:
    """Describes one limit, or every limit when no name is given.

    Args:
        engine: The session whose limits to show.
        name: A limit name, or empty text for all limits.
    """
    current = engine.limits.as_dict()
    names = [name] if name else list(current)
    if name and name not in current:
        return Reply(
            False, f"Unknown limit '{name}'. Known limits: {', '.join(current)}."
        )
    rows = []
    for key in names:
        fixed = "" if LIMIT_INFO[key].runtime else ", fixed at start"
        default = getattr(DEFAULTS, key)
        rows.append(
            f"  {key} = {current[key]} (default {default}{fixed}): {LIMIT_INFO[key].help}"
        )
    return Reply(True, "\n".join(rows))
