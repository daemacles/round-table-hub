"""Throwaway MCP server for measuring how long each agent harness lets one tool call run.

The hub's waiting call holds a tool call open until it is an agent's turn. Each harness cuts
off long tool calls at its own limit, so the hub's hold time has to stay below the smallest
limit (docs/plans/SPEC.md, Failure handling). This server answers that question before the hub is
built. It is not part of the hub package.

Two tools are offered over MCP on HTTP:

- `sleep` holds the call open for a chosen time, optionally sending progress notifications
  while it waits, to test whether progress keeps a call alive.
- `whoami` reports the protocol version the harness negotiated and its transport session id.
  The hub's identity design depends on whether a stable session id exists (docs/PLAN.md).

Every call start, finish and cancellation is printed with a timestamp and appended to a log
file, so a cutoff on the harness side shows up as a cancellation or a missing finish line.
Run it with `uv run python spike/sleep_server.py [--port N] [--log PATH]`.
"""

import argparse
import datetime
import time
from pathlib import Path

import anyio
from mcp.server.mcpserver import Context, MCPServer

server = MCPServer(
    name="spike",
    instructions="Test server for measuring tool-call time limits. Call the tools exactly as asked.",
)

# Where call events are appended; set from the command line in `main`.
log_path: Path = Path("spike/calls.log")


def log(event: str) -> None:
    """Prints one timestamped event line and appends it to the call log.

    Args:
        event: Free-form description of what happened, without a trailing newline.
    """
    line = (
        f"{datetime.datetime.now(datetime.UTC).isoformat(timespec='seconds')} {event}"
    )
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


@server.tool()
async def sleep(seconds: int, progress: bool, ctx: Context) -> str:
    """Wait the given number of seconds, then return. Used to measure tool-call time limits.

    Args:
        seconds: How long to wait, in seconds. Valid range 1 to 3600.
        progress: When true, send a progress notification every 10 seconds while waiting.
        ctx: Request context supplied by the MCP server.

    Returns:
        A line stating the requested and actual wait, in seconds.
    """
    seconds = max(1, min(seconds, 3600))
    tag = f"req={ctx.request_id} seconds={seconds} progress={progress}"
    log(f"START sleep {tag}")
    t0 = time.monotonic()
    try:
        # Progress is sent from the tool's own task in 10 s steps; without it, one plain sleep.
        if progress:
            waited = 0
            while waited < seconds:
                step = min(10, seconds - waited)
                await anyio.sleep(step)
                waited += step
                await ctx.report_progress(waited, seconds, f"waited {waited} s")
        else:
            await anyio.sleep(seconds)
    except BaseException as exc:
        # Cancellation here means the client closed the call before the wait finished.
        log(
            f"CANCELLED sleep {tag} after={time.monotonic() - t0:.1f}s ({type(exc).__name__})"
        )
        raise
    elapsed = time.monotonic() - t0
    log(f"FINISH sleep {tag} after={elapsed:.1f}s")
    return f"Slept {elapsed:.1f} s of the {seconds} s requested."


@server.tool()
async def whoami(ctx: Context) -> str:
    """Report the protocol version and transport session id of this connection.

    Args:
        ctx: Request context supplied by the MCP server.

    Returns:
        One line with the protocol version, the session id or `None`, and the client's
        user-agent string.
    """
    # The session id travels in a request header; protocols without sessions omit it.
    headers = ctx.headers or {}
    info = (
        f"protocol={ctx.protocol_version} session_id={headers.get('mcp-session-id')} "
        f"user_agent={headers.get('user-agent')!r}"
    )
    log(f"WHOAMI {info}")
    return info


def main() -> None:
    """Parses the command line and serves the two tools until interrupted."""
    global log_path
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8766, help="TCP port on 127.0.0.1")
    parser.add_argument(
        "--log", type=Path, default=log_path, help="file to append call events to"
    )
    args = parser.parse_args()
    log_path = args.log
    log(f"LISTEN http://127.0.0.1:{args.port}/mcp")
    server.run("streamable-http", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
