"""Command-line entry point that starts the hub: `roundtable-hub`.

Parses options, creates a new session or reopens an existing transcript, prints the address
agents should register and the transcript path, then serves until interrupted
(docs/plans/SPEC.md, Hub functionality). A port already in use is reported before anything is
written, with a non-zero exit status.

Limit flags given when reopening a transcript are applied after the recorded values and are
recorded as changes, so the transcript still explains every value in force.
"""

import argparse
import asyncio
import datetime
import os
import socket
import sys
import time
from collections.abc import Callable
from pathlib import Path

from roundtable import hub_ports, key_store, logfile, notify, transcript
from roundtable.console import Console
from roundtable.engine import Engine, Refusal
from roundtable.entry import Entry
from roundtable.limits import DEFAULTS, LIMIT_INFO, LimitError, Limits
from roundtable.reconcile import git_runner, reconcile_merged
from roundtable.restart_preflight import code_change_checker, preflight_checker
from roundtable.server import Hub
from roundtable.web import MOUNT_PATH

DEFAULT_PORT = 8765

# Exit status when the hub cannot start: port in use, unreadable transcript, bad option.
EXIT_CANNOT_START = 2


def build_parser() -> argparse.ArgumentParser:
    """Returns the parser for the hub's command-line options, one flag per limit included."""
    parser = argparse.ArgumentParser(
        prog="roundtable-hub", description="Run the Round Table Hub on 127.0.0.1."
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"TCP port (default {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--transcript-dir",
        type=Path,
        default=Path("transcripts"),
        help="directory for new session files (default ./transcripts)",
    )
    parser.add_argument(
        "--transcript", type=Path, help="reopen this existing session file, paused"
    )
    parser.add_argument(
        "--resume-latest",
        action="store_true",
        help="reopen the newest session in --transcript-dir if it has not ended; "
        "this is the default, and the flag is kept so older launch lines still work",
    )
    parser.add_argument(
        "--new",
        action="store_true",
        help="start a new session even when the newest one has not ended; "
        "the new session still links the one before it",
    )
    parser.add_argument(
        "--log-file",
        help="copy everything the hub prints to this file, or 'off' "
        "(default hub.log in --transcript-dir)",
    )
    parser.add_argument(
        "--no-web",
        action="store_true",
        help="do not serve the browser client at /ui",
    )
    parser.add_argument(
        "--no-restart-guard",
        action="store_true",
        help="let agents propose a restart with no hub code changed since start and inside "
        "the cooldown; for hubs that test restarts (the human's /restart is never held)",
    )
    # Limit flags default to None so a reopen can tell which ones the user actually gave.
    for name, info in LIMIT_INFO.items():
        parser.add_argument(
            f"--{name.replace('_', '-')}",
            dest=name,
            metavar="VALUE",
            help=f"{info.help} (default {getattr(DEFAULTS, name)})",
        )
    return parser


def port_free(port: int) -> bool:
    """Tells whether nothing is listening on the given port of 127.0.0.1."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _queue_path(transcript_path: Path) -> Path:
    """Returns the file where a session's waiting human messages are stored.

    Beside the transcript and named after it, so two sessions in one directory cannot read
    each other's queue, and the pair is recognisable as belonging together to whoever cleans
    up after a stop.
    """
    return transcript_path.with_name(transcript_path.stem + "-human-queue.json")


def _previous_loader(
    directory: Path, previous: dict[str, object] | None
) -> Callable[[], list[Entry]] | None:
    """Returns how to load the session a session follows, for `read_transcript`.

    Args:
        directory: The directory both sessions' transcripts live in.
        previous: The link from the session's first entry, or `None` when it names none.

    Returns:
        A function that loads the earlier transcript, or `None` when there is none to load.
        The function raises `ValueError` when the file is unreadable as a transcript, and
        `OSError` when it cannot be opened.
    """
    if not previous:
        return None
    # Only a bare file name is honoured, so a crafted link cannot read outside the directory.
    prev_path = directory / Path(str(previous["file"])).name

    def load() -> list[Entry]:
        try:
            return transcript.load(prev_path)
        except transcript.TranscriptError as exc:
            raise ValueError(str(exc)) from exc

    return load


def main(argv: list[str] | None = None) -> int:
    """Starts the hub and serves until interrupted.

    Args:
        argv: Command-line arguments without the program name; `None` reads them from the
            process.

    Returns:
        The process exit status: zero after a clean stop, non-zero when the hub cannot start.
    """
    args = build_parser().parse_args(argv)
    given = {
        name: getattr(args, name)
        for name in LIMIT_INFO
        if getattr(args, name) is not None
    }
    limits = Limits()
    console = Console(lambda: limits.verbose)
    if not port_free(args.port):
        console.warn(
            f"error: port {args.port} on 127.0.0.1 is already in use; choose another with --port"
        )
        return EXIT_CANNOT_START

    # After the port check, which must write nothing (docs/plans/SPEC.md, Hub functionality).
    log_path = None
    if args.log_file != "off":
        log_path = (
            Path(args.log_file) if args.log_file else args.transcript_dir / "hub.log"
        )
        try:
            logfile.install(log_path)
        except OSError as exc:
            console.warn(f"warning: cannot write the log file {log_path}: {exc}")
            log_path = None


    try:
        # Reopening is the default, so a plain restart never forks the transcript into a
        # second session (#38 of session 2026-12-09T08-50-14Z, approved by Jim at its #43).
        if args.new and args.transcript:
            raise ValueError("--new and --transcript cannot be used together")
        if not args.new and not args.transcript:
            args.transcript = transcript.latest_open(args.transcript_dir)
        if args.transcript:
            path = args.transcript
            entries = transcript.load(path)
            writer = transcript.TranscriptWriter(path)
            engine = Engine.restore(
                entries,
                limits,
                sink=writer.append,
                clock=time.time,
                log=console.info,
                queue=hub_ports.FileHumanQueue(_queue_path(path), console.warn),
                keys=key_store.load(key_store.path_for(path)),
            )
            for name, value in given.items():
                if LIMIT_INFO[name].runtime:
                    # Only a real change is recorded, so restarting with the same flags adds
                    # nothing to the transcript.
                    wanted = Limits()
                    wanted.set_from_text(name, value, at_runtime=True)
                    if getattr(wanted, name) != getattr(engine.limits, name):
                        engine.set_limit(name, value)
                else:
                    flag = name.replace("_", "-")
                    console.warn(
                        f"warning: {name} is fixed for a reopened session; ignoring --{flag}"
                    )
            console.info(f"reopened session from {path}, state {engine.state}")
            console.info(
                f"human messages typed during a turn wait in {_queue_path(path)} and are"
                " recorded when the session reopens"
            )
        else:
            for name, value in given.items():
                limits.set_from_text(name, value, at_runtime=False)
            before = transcript.newest(args.transcript_dir)
            previous = (
                {"file": before.name, "last_seq": len(transcript.load(before))}
                if before is not None
                else None
            )
            path = transcript.new_path(
                args.transcript_dir, datetime.datetime.now(datetime.UTC)
            )
            writer = transcript.TranscriptWriter(path)
            engine = Engine(
                limits,
                sink=writer.append,
                clock=time.time,
                log=console.info,
                queue=hub_ports.FileHumanQueue(_queue_path(path), console.warn),
                previous=previous,
            )
    except (
        LimitError,
        Refusal,
        ValueError,
        OSError,
        transcript.TranscriptError,
    ) as exc:
        console.warn(f"error: {exc}")
        return EXIT_CANNOT_START

    engine.previous_loader = _previous_loader(path.parent, engine.previous)

    # Every working key goes beside the transcript, so a planned restart can give them back.
    keys_path = key_store.path_for(path)
    engine.key_sink = lambda keys: key_store.save(keys_path, keys)

    # Merges made while the hub was stopped would otherwise leave their tasks blocking others.
    merged, warnings = reconcile_merged(
        engine, git_runner(Path.cwd()), path.parent / "merged.json"
    )
    for line in warnings:
        console.warn(f"warning: {line}")
    if merged:
        console.info(f"tasks found merged on main: {', '.join(merged)}")
    console.info(f"listening: agents register http://127.0.0.1:{args.port}/mcp")
    console.info(f"human client: roundtable --hub http://127.0.0.1:{args.port}")
    if not args.no_web:
        console.info(f"web client: http://127.0.0.1:{args.port}{MOUNT_PATH}/")
    console.info(f"transcript: {path.resolve()}")
    if log_path:
        console.info(f"log file: {log_path.resolve()}")
    hub = Hub(
        engine,
        console,
        args.port,
        web=not args.no_web,
        tasks_file=path.parent / "tasks.json",
        media_dir=path.parent / "media",
        notify_file=path.parent / notify.FILE_NAME,
    )
    # The restart checks need the repository a restart loads; outside git there is none,
    # and proposals and restarts go ahead unchecked, with the agents' restart guard off.
    if hub.repo is not None:
        engine.restart_preflight = preflight_checker(hub.repo, path.resolve())
        # Built now, at start, so the guard compares against the code this hub loaded.
        if not args.no_restart_guard:
            engine.restart_code_check = code_change_checker()
    try:
        asyncio.run(hub.serve())
    except KeyboardInterrupt:
        # The web server re-raises the interrupt after its own clean shutdown.
        pass
    except OSError as exc:
        console.warn(f"error: {exc}")
        return EXIT_CANNOT_START
    finally:
        writer.close()
    if hub.restart_requested:
        restart(console, sys.argv[1:] if argv is None else argv)
    console.info("stopped")
    return 0


# Printed as the hub restarts, so the moment stands out when scrolling the terminal
# (transcript of 2026-12-03, entry 423).
RESTART_BANNER = r""" ____  _____ ____ _____  _    ____ _____
|  _ \| ____/ ___|_   _|/ \  |  _ \_   _|
| |_) |  _| \___ \ | | / _ \ | |_) || |
|  _ <| |___ ___) || |/ ___ \|  _ < | |
|_| \_\_____|____/ |_/_/   \_\_| \_\|_|"""


def restart_banner() -> str:
    """Returns the restart banner framed by blank lines, ready to print."""
    return f"\n{RESTART_BANNER}\n"


def restart(console: Console, argv: list[str]) -> None:
    """Replaces this process with a fresh hub on the code now on disk, reopening the session.

    Args:
        console: Where to report the restart.
        argv: The options this hub was started with. `--new` is dropped, since it would
            start yet another session, and `--resume-latest` is added unless a transcript
            was named, so the new hub reopens the session that was running.

    Side effects:
        Does not return: the process image is replaced, keeping its process id and terminal.
    """
    # argparse also accepts an unambiguous prefix such as `--ne`, so those go too.
    argv = [a for a in argv if not (len(a) >= 4 and "--new".startswith(a))]
    if "--transcript" not in argv and "--resume-latest" not in argv:
        argv = [*argv, "--resume-latest"]
    print(restart_banner(), flush=True)
    console.info("restarting")
    os.execv(sys.executable, [sys.executable, "-m", "roundtable.cli", *argv])


if __name__ == "__main__":
    sys.exit(main())
