"""The human's terminal client: `roundtable --hub http://127.0.0.1:8765`.

Shows the transcript live, with a status bar for the session state, round and token holder,
and reads one line at a time from the human. A line starting with a slash is a command; any
other line is a message the hub delivers at the next turn boundary (docs/SPEC.md, Human
client). The hub does all parsing and rule checking; this program only displays.

Two tasks share the terminal. One long-polls the hub's events route and prints each new entry
above the input line; the other reads input and posts it to the hub. If the hub is unreachable
the client keeps retrying, and the status bar says so.
"""

import argparse
import asyncio
import html
import sys
from typing import Any

import httpx
from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.shortcuts import print_formatted_text

# Speaker colors, assigned in order of first appearance; the human and the hub have fixed ones.
PALETTE = ["ansicyan", "ansimagenta", "ansiyellow", "ansiblue", "ansired"]
HUMAN_STYLE = "ansigreen"


class Client:
    """One terminal session attached to a hub.

    Remembers the newest sequence number shown and the latest status snapshot, so the status
    bar and the event stream stay in step. Runs on one event loop; not thread-safe.
    """

    def __init__(self, base_url: str) -> None:
        """Prepares a client for the hub at the given base URL, without connecting yet.

        Args:
            base_url: The hub's address, for example `http://127.0.0.1:8765`.
        """
        self.base = base_url.rstrip("/")
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0))
        self.last_seq = 0
        self.status: dict[str, Any] = {}
        self.connected = False
        self.colors: dict[str, str] = {}

    # ----- Display ---------------------------------------------------------------------------

    def color_for(self, speaker: str) -> str:
        """Returns the display color for a speaker, assigning the next free one if new."""
        if speaker not in self.colors:
            self.colors[speaker] = PALETTE[len(self.colors) % len(PALETTE)]
        return self.colors[speaker]

    def show_entry(self, entry: dict[str, Any]) -> None:
        """Prints one transcript entry above the input line."""
        seq, rnd, who = entry["seq"], entry["round"], entry["speaker"]
        text = html.escape(entry["text"])
        if entry["kind"] == "system":
            print_formatted_text(
                HTML(
                    f"<ansibrightblack><i>#{seq} r{rnd} ·· {text}</i></ansibrightblack>"
                )
            )
            return
        style = (
            HUMAN_STYLE
            if who == self.status.get("human", "jim")
            else self.color_for(who)
        )
        vote = (
            " <ansibrightblack>[votes done]</ansibrightblack>" if entry["done"] else ""
        )
        if entry["kind"] == "pass":
            body = f" <i>passes</i>{vote}" + (f": {text}" if text else "")
            print_formatted_text(
                HTML(f"<b>#{seq}</b> r{rnd} <{style}><b>{who}</b></{style}>{body}")
            )
            return
        print_formatted_text(
            HTML(
                f"<b>#{seq}</b> r{rnd} <{style}><b>{who}</b></{style}>{vote}\n{text}\n"
            )
        )

    def show_reply(self, ok: bool, text: str) -> None:
        """Prints the hub's reply to a line the human typed."""
        style = "ansigreen" if ok else "ansired"
        print_formatted_text(HTML(f"<{style}>» {html.escape(text)}</{style}>"))

    def toolbar(self) -> HTML:
        """Returns the status bar: session state, round, token holder, queue and goal."""
        if not self.connected:
            return HTML(f"<b>hub unreachable at {html.escape(self.base)}; retrying</b>")
        s = self.status
        parts = [f"<b>{s.get('state', '?')}</b>", f"round {s.get('round', 0)}"]
        if s.get("holder"):
            parts.append(
                f"token: <b>{html.escape(s['holder'])}</b> until {html.escape(s.get('deadline') or '')}"
            )
        if s.get("pause_pending"):
            parts.append("pausing after this turn")
        if s.get("state") == "paused" and s.get("pause_reason"):
            parts.append(html.escape(s["pause_reason"]))
        if s.get("queued"):
            parts.append(f"{s['queued']} message(s) queued")
        goal = s.get("goal") or "no goal yet; /start <goal>"
        parts.append(f"goal: {html.escape(goal[:80])}")
        return HTML(" | ".join(parts))

    # ----- Hub traffic -----------------------------------------------------------------------

    async def follow(self) -> None:
        """Prints new transcript entries as they arrive, for as long as the client runs."""
        while True:
            try:
                resp = await self.http.get(
                    f"{self.base}/human/events", params={"since_seq": self.last_seq}
                )
                resp.raise_for_status()
                data = resp.json()
                self.connected = True
            except httpx.HTTPError, ValueError:
                self.connected = False
                await asyncio.sleep(2)
                continue
            self.status = data["status"]
            for entry in data["entries"]:
                self.show_entry(entry)
                self.last_seq = entry["seq"]

    async def send(self, line: str) -> None:
        """Sends one typed line to the hub and shows its reply."""
        try:
            resp = await self.http.post(f"{self.base}/human/line", json={"line": line})
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self.show_reply(False, f"could not reach the hub: {exc}")
            return
        self.show_reply(data["ok"], data["text"])
        try:
            self.status = (await self.http.get(f"{self.base}/status")).json()
        except httpx.HTTPError, ValueError:
            pass

    async def run(self) -> None:
        """Runs the display and the input line until the human presses Ctrl-D or Ctrl-C."""
        session: PromptSession[str] = PromptSession(
            bottom_toolbar=self.toolbar, refresh_interval=1.0
        )
        follower = asyncio.create_task(self.follow())
        print_formatted_text(
            HTML(
                "<b>Round Table Hub.</b> Type a message, or /help for commands. Ctrl-D quits."
            )
        )
        try:
            with patch_stdout():
                while True:
                    try:
                        line = await session.prompt_async("you> ")
                    except EOFError, KeyboardInterrupt:
                        return
                    if line.strip():
                        await self.send(line)
        finally:
            follower.cancel()
            await self.http.aclose()


def main(argv: list[str] | None = None) -> int:
    """Parses the command line and runs the client.

    Args:
        argv: Arguments without the program name; `None` reads them from the process.

    Returns:
        The process exit status.
    """
    parser = argparse.ArgumentParser(
        prog="roundtable", description="Human client for the Round Table Hub."
    )
    parser.add_argument(
        "--hub",
        default="http://127.0.0.1:8765",
        help="hub address (default %(default)s)",
    )
    args = parser.parse_args(argv)
    try:
        asyncio.run(Client(args.hub).run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
