"""Runs acceptance tests 9 and 10 of docs/plans/SPEC.md headless, with real Claude Code and Antigravity.

Each test starts its own hub, starts one headless session per harness with the standing prompt
(docs/standing-prompt.md), plays the human over the hub's HTTP routes, and checks the
transcript afterwards. The agents are allowed the hub's tools and nothing else.

- `wait`: acceptance 9. A silent placeholder takes seat 1, so the two real agents must wait
  through its whole turn, longer than ten minutes, before their own. Harness configuration is
  left at its defaults, the strictest case.
- `live`: acceptance 10, as a dry run. The two agents discuss a small goal for three rounds,
  and the human interjects once during the first turn.

This spends real model calls on the user's logins, so it is run by hand, not by pytest:

    uv run python scripts/live_acceptance.py wait|live [--port N] [--out DIR]

Prints a pass or fail line per check and exits non-zero if any check failed.
"""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import anyio
import httpx
from mcp import Client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_child import start_hub, stop_hub

ROOT = Path(__file__).resolve().parent.parent

# Seconds the placeholder's turn lasts in the wait test; over ten minutes, per acceptance 9.
WAIT_TURN_S = 610

# The harnesses' own tool-timeout error text, as measured in docs/notes/harness-limits.md. Plain
# words like "timed out" also appear in hub timeout events that agents quote, so are not used.
HARNESS_TIMEOUT_ERRORS = ("sent no response or progress", "context deadline exceeded")

LIVE_GOAL = (
    "Agree on a name for a small command-line tool that converts Markdown tables to CSV. "
    "Propose or critique names; keep each post under 80 words."
)


def standing_prompt(name: str) -> str:
    """Returns the standing prompt from docs/standing-prompt.md with the seat name filled in."""
    text = (ROOT / "docs/standing-prompt.md").read_text()
    block = re.search(r"```text\n(.*?)```", text, re.DOTALL)
    assert block, "standing prompt block not found"
    return block.group(1).replace("<name>", name)


def start_claude(workdir: Path, url: str, name: str) -> subprocess.Popen[bytes]:
    """Starts a headless Claude Code seat whose only allowed tools are the hub's."""
    workdir.mkdir(parents=True, exist_ok=True)
    config = workdir / "mcp.json"
    config.write_text(
        json.dumps({"mcpServers": {"roundtable": {"type": "http", "url": url}}})
    )
    cmd = [
        "claude",
        "-p",
        standing_prompt(name),
        "--mcp-config",
        str(config),
        "--strict-mcp-config",
        "--allowedTools",
        "mcp__roundtable",
        "--output-format",
        "json",
    ]
    return subprocess.Popen(
        cmd,
        cwd=workdir,
        stdout=(workdir / "out.json").open("wb"),
        stderr=(workdir / "err.txt").open("wb"),
    )


def start_agy(workdir: Path, url: str, name: str) -> subprocess.Popen[bytes]:
    """Starts a headless Antigravity seat whose only pre-approved tools are the hub's."""
    (workdir / ".agents").mkdir(parents=True, exist_ok=True)
    (workdir / ".agents/mcp_config.json").write_text(
        json.dumps({"mcpServers": {"roundtable": {"serverUrl": url}}})
    )
    settings = {
        "permissions": {"allow": ["mcp(roundtable/*)"]},
        "trustedWorkspaces": [str(workdir)],
    }
    cmd = [
        "agy",
        "-p",
        standing_prompt(name),
        "--settings",
        json.dumps(settings),
        "--output-format",
        "text",
    ]
    return subprocess.Popen(
        cmd,
        cwd=workdir,
        stdout=(workdir / "out.txt").open("wb"),
        stderr=(workdir / "err.txt").open("wb"),
    )


class Human:
    """Plays the human over the hub's HTTP routes."""

    def __init__(self, base: str) -> None:
        """Prepares to talk to the hub at the given base URL."""
        self.base = base

    def line(self, text: str) -> dict:
        """Sends one input line and returns the hub's reply."""
        reply = httpx.post(
            f"{self.base}/human/line", json={"line": text}, timeout=10
        ).json()
        print(f"  human> {text}  => {reply['text']}", flush=True)
        return reply

    def status(self) -> dict:
        """Returns the hub's status snapshot."""
        return httpx.get(f"{self.base}/status", timeout=10).json()

    def wait_for(self, predicate, timeout_s: float, what: str) -> dict:
        """Polls the status every two seconds until the predicate holds.

        Raises:
            TimeoutError: The predicate did not hold in time.
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                status = self.status()
            except httpx.HTTPError:
                # The hub may still be starting; keep polling until the deadline.
                time.sleep(0.5)
                continue
            if predicate(status):
                return status
            time.sleep(2)
        raise TimeoutError(f"timed out waiting for {what}; last status {self.status()}")


async def join_placeholder(url: str) -> None:
    """Joins a silent placeholder seat that never posts."""
    async with Client(url) as client:
        await client.call_tool(
            "join",
            {"name": "placeholder", "description": "silent seat that never posts"},
        )


def check(results: list[bool], ok: bool, label: str) -> None:
    """Prints one check's outcome and records it."""
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}: {label}", flush=True)


def main() -> int:
    """Runs the chosen test and returns the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("test", choices=["wait", "live"])
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--out", type=Path, default=ROOT / "live-runs")
    args = parser.parse_args()
    out = (args.out / f"{args.test}-{time.strftime('%Y%m%dT%H%M%S')}").resolve()
    out.mkdir(parents=True)
    url, base = f"http://127.0.0.1:{args.port}/mcp", f"http://127.0.0.1:{args.port}"

    # The wait test gives the silent seat a turn longer than ten minutes; the live test needs
    # only enough time for real turns.
    turn = WAIT_TURN_S if args.test == "wait" else 600
    rounds = 1 if args.test == "wait" else 3
    # A hard kill of this script skips the `finally` below; `start_hub` makes the hub die
    # with it anyway (transcript entry 3288).
    hub = start_hub(
        [
            "--port",
            str(args.port),
            "--transcript-dir",
            str(out / "transcripts"),
            "--turn-timeout-s",
            str(turn),
            "--max-rounds",
            str(rounds),
        ],
        stdout=(out / "hub.out").open("wb"),
        stderr=(out / "hub.err").open("wb"),
    )
    human = Human(base)
    procs: list[subprocess.Popen[bytes]] = []
    results: list[bool] = []
    try:
        human.wait_for(lambda s: s["state"] == "lobby", 15, "hub start")
        if args.test == "wait":
            anyio.run(join_placeholder, url)
        procs.append(start_claude(out / "claude", url, "claude"))
        procs.append(start_agy(out / "gemini", url, "gemini"))
        expected = 3 if args.test == "wait" else 2
        human.wait_for(lambda s: len(s["roster"]) == expected, 300, "agents to join")
        print(f"roster: {[r['name'] for r in human.status()['roster']]}", flush=True)
        started = time.monotonic()
        if args.test == "wait":
            human.line(
                "/start Each agent: post one sentence saying how long you waited, then wait for the end."
            )
        else:
            human.line(f"/start {LIVE_GOAL}")
            human.wait_for(
                lambda s: s["holder"] == "claude", 120, "claude's first turn"
            )
            human.line("Please also consider how easy each name is to type.")
        limit = WAIT_TURN_S + 1200 if args.test == "wait" else 3600
        stop_by = time.monotonic() + limit
        while True:
            final = human.wait_for(
                lambda s: s["state"] != "running",
                max(1.0, stop_by - time.monotonic()),
                "the session to stop running",
            )
            # The agents may all vote the goal met before the round cap; the hub then pauses
            # for the human, who declines here so the test still covers every round.
            if final["state"] == "paused" and "voted" in final["pause_reason"]:
                human.line("Not done yet: refine your choice for another round.")
                human.line("/resume")
                continue
            break
        print(
            f"session {final['state']} after {time.monotonic() - started:.0f} s",
            flush=True,
        )
        for proc in procs:
            try:
                proc.wait(timeout=300)
            except subprocess.TimeoutExpired:
                proc.kill()
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
        stop_hub(hub)

    (transcript,) = (out / "transcripts").glob("*.jsonl")
    lines = [json.loads(line) for line in transcript.read_text().splitlines()]
    speech = [
        (e["speaker"], e["round"])
        for e in lines
        if e["kind"] in ("message", "pass") and e["speaker"] != "jim"
    ]
    print("posts:", speech)
    check(
        results,
        [e["seq"] for e in lines] == list(range(1, len(lines) + 1)),
        "seq numbers 1..n with no gaps",
    )
    check(results, final["state"] == "ended", "session ended at the round cap")
    if args.test == "wait":
        events = [e["event"]["type"] for e in lines if e.get("event")]
        check(
            results,
            "timeout" in events,
            "placeholder's turn timed out after its full turn",
        )
        check(
            results,
            speech == [("claude", 1), ("gemini", 1)],
            "both real agents posted after the long wait",
        )
    else:
        order = [n for n, _ in speech]
        check(
            results,
            order == ["claude", "gemini"] * 3,
            "strict claude/gemini alternation for 3 rounds",
        )
        human_seq = next(e["seq"] for e in lines if e["speaker"] == "jim")
        first_claude = next(e["seq"] for e in lines if e["speaker"] == "claude")
        first_gemini = next(e["seq"] for e in lines if e["speaker"] == "gemini")
        check(
            results,
            first_claude < human_seq < first_gemini,
            "interjection landed after claude's turn, before gemini's",
        )
    for name in ("claude", "gemini"):
        err = (out / name / "err.txt").read_text()
        outputs = "".join(p.read_text() for p in (out / name).glob("out.*"))
        found = [m for m in HARNESS_TIMEOUT_ERRORS if m in outputs + err]
        check(results, not found, f"{name}: no harness timeout error {found or ''}")
    print(f"artifacts: {out}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
