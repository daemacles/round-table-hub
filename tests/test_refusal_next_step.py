"""Every refusal an agent can meet names the next thing to do.

From the PMB analysis, section 3 (transcript entries 3360 and 3363): a refusal is only as
useful as the step it points to, as the stale-key refusal showed when it named the restart
(entry 3365). Each `refuse_*` message must name a tool to call, a field to post again with,
or a human command, unless it is listed in `HUMAN_CONSOLE` with the reason it is exempt.
A new refusal therefore fails here until it names a step or is exempted on purpose.
"""

import inspect
import re

import pytest
from test_engine import seated

from roundtable import messages
from roundtable.engine import Refusal

# Refusals only the human sees at the console, where /help lists every command; each
# states the session's state, which is the whole answer to the command just typed.
HUMAN_CONSOLE = {
    "refuse_not_lobby",
    "refuse_too_few",
    "refuse_cannot_pause",
    "refuse_not_paused",
    "refuse_nothing_to_skip",
}

# A next step: a tool to call, a post to make again, a human or agent command, or a person
# to ask.
_NEXT_STEP = re.compile(
    # A tool counts only as an instruction, since "reply" or "join" also appear as nouns.
    r"\b[Cc]all (?:join|wait_for_turn|heartbeat|reply|read_transcript|leave)\b"
    r"|\b[Jj]oin again\b"
    r"|\b[Pp]ost (?:it )?(?:again|without|the|on|with|after)\b"
    r"|\bStop\b|Ask the human|/\w+|\btasks=\[|task_updates=\["
    r"|\b(?:Write|Choose|Use|Shorten|Fix|Join|Wait|Go heads down|Claim|Name|Move on)\b"
)


def _sample(param: inspect.Parameter) -> object:
    """A stand-in argument for one parameter of a refusal builder."""
    annotation = str(param.annotation)
    if "int" in annotation and "str" not in annotation:
        return 3
    if "Sequence" in annotation or "list" in annotation:
        return ["x"]
    return "x"


AGENT_FACING = sorted(
    name
    for name, fn in inspect.getmembers(messages, inspect.isfunction)
    if name.startswith("refuse_") and name not in HUMAN_CONSOLE
)


@pytest.mark.parametrize("name", AGENT_FACING)
def test_each_agent_facing_refusal_names_a_next_step(name: str) -> None:
    fn = getattr(messages, name)
    args = [_sample(p) for p in inspect.signature(fn).parameters.values()]
    text = fn(*args)
    assert _NEXT_STEP.search(text), f"{name} names no next step: {text!r}"


def test_the_exempt_list_names_only_real_refusals() -> None:
    assert all(callable(getattr(messages, name, None)) for name in HUMAN_CONSOLE)


def test_a_blocked_claim_names_each_blockers_state_and_owner() -> None:
    engine, _stored, _clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "mine", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "later", tasks=[{"title": "two", "owns": ["two"], "needs": ["T1"]}])
    engine.post(a, "", kind="pass")
    with pytest.raises(Refusal) as refused:
        engine.post(b, "taking it", task_updates=[{"id": "T2", "claim": True}])
    assert "needs T1 merged first" in str(refused.value)
    assert "T1 is claimed by a" in str(refused.value)
    assert "Claim it after they merge" in str(refused.value)


def test_an_overlapping_path_added_later_names_the_way_forward() -> None:
    engine, _stored, _clock, (a, b) = seated(2)
    engine.start("goal")
    engine.post(a, "mine", tasks=[{"title": "one", "owns": ["one"], "claim": True}])
    engine.post(b, "theirs", tasks=[{"title": "two", "owns": ["two"], "claim": True}])
    engine.post(a, "", kind="pass")
    with pytest.raises(Refusal) as refused:
        engine.post(b, "more", task_updates=[{"id": "T2", "add_owns": ["one"]}])
    assert "Wait for T1 to be merged" in str(refused.value)
