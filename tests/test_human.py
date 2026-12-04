"""The human's side: command parsing in the hub, and the terminal client's display.

Command tests drive the parser against an engine directly. Client tests run its event-following
loop against a real hub for a moment and capture what it would print, since the interactive
input line itself needs a terminal and is checked by hand.
"""

from pathlib import Path

import anyio
import pytest
from conftest import Agent, HubProcess

from roundtable import human_client
from roundtable.engine import Engine
from roundtable.human_commands import handle_line
from roundtable.limits import Limits


def engine_with_two() -> Engine:
    """Returns an engine in the lobby with agents a and b joined."""
    engine = Engine(Limits(random_first=False), sink=lambda e: None, clock=lambda: 0.0)
    engine.join("a", "first")
    engine.join("b", "second")
    return engine


def test_plain_line_is_a_message_and_starts_the_session() -> None:
    # The human's first message starts the session (transcript of 2026-12-03, entry 374).
    engine = engine_with_two()
    reply = handle_line(engine, "hello there")
    assert reply.ok and "started" in reply.text
    assert "hello there" in [e.text for e in engine.entries]
    assert engine.state.value == "running"


def test_every_command_is_recognized() -> None:
    engine = engine_with_two()
    for line in (
        "/get",
        "/get max_rounds",
        "/set max_rounds 4",
        "/who",
        "/start go",
        "/pause",
        "/resume",
        "/skip",
        "/help",
        "/end",
    ):
        reply = handle_line(engine, line)
        assert reply.ok, (line, reply.text)


def test_who_shows_seat_order_and_holder() -> None:
    engine = engine_with_two()
    handle_line(engine, "/start go")
    text = handle_line(engine, "/who").text
    assert "1. a: first (holds the token)" in text and "2. b: second" in text


def test_get_shows_value_default_and_fixed_limits() -> None:
    engine = engine_with_two()
    handle_line(engine, "/set max_rounds 7")
    text = handle_line(engine, "/get max_rounds").text
    assert "max_rounds = 7 (default 20)" in text
    assert "fixed at start" in handle_line(engine, "/get max_seats").text


def test_bad_lines_are_refused_not_raised() -> None:
    engine = engine_with_two()
    for line in (
        "/nope",
        "/set max_rounds",
        "/set max_rounds -3",
        "/set max_seats 9",
        "/get nope",
        "/pause",
        "/goal gone",
    ):
        assert not handle_line(engine, line).ok, line


@pytest.mark.anyio
async def test_client_follows_and_formats_entries(
    hub: HubProcess, monkeypatch: pytest.MonkeyPatch
) -> None:
    printed: list[str] = []
    monkeypatch.setattr(
        human_client,
        "print_formatted_text",
        lambda text: printed.append(str(text.value)),
    )
    async with Agent(hub.url, "claude") as a, Agent(hub.url, "gemini") as b:
        await a.join()
        await b.join()
        hub.human("/start <check> escaping & formatting")
        await a.wait_until("your_turn")
        await a.post("a <b>bold</b> claim", done=True)
        client = human_client.Client(hub.base)
        with anyio.move_on_after(1.5):
            await client.follow()
        await client.http.aclose()
    joined = "\n".join(printed)
    assert "&lt;b&gt;bold&lt;/b&gt;" in joined
    assert "[votes done]" in joined
    assert "<i>#" in joined
    assert client.status["holder"] == "gemini"
    toolbar = client.toolbar().value
    assert "token: <b>gemini</b>" in toolbar
    # The /start opening line reaches the agents in the start entry, escaped like any other.
    assert "&lt;check&gt;" in joined


def test_toolbar_reports_unreachable_hub(tmp_path: Path) -> None:
    client = human_client.Client("http://127.0.0.1:9")
    assert "unreachable" in client.toolbar().value


def test_command_argument_may_start_on_the_next_line() -> None:
    # The web client's input box is multi-line, so the goal can follow the command on a new line.
    engine = engine_with_two()
    reply = handle_line(engine, "/start\nfirst line\nsecond line")
    assert reply.ok, reply.text
    assert engine.status().goal == "first line\nsecond line"
