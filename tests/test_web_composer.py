"""Tests for pure mention and slash-command completion helpers in `composer.js`.

Exercises `buildMentionCandidates` and `findCompletionCandidates` under Node ESM without
requiring a browser DOM.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_COMPOSER_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "composer.js"


def _call_composer(expr: str) -> object:
    """Evaluates an expression against `composer.js` under Node ESM."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const composer = await import(pathToFileURL({json.dumps(str(_COMPOSER_JS))}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_build_mention_candidates_lists_and_filters_seats_and_human() -> None:
    roster = [
        {"name": "Claude", "description": "reviewer"},
        {"name": "Gemini", "description": "implementer"},
    ]
    all_items = _call_composer(
        f"composer.buildMentionCandidates({json.dumps(roster)}, 'jim', 3, 4, '')"
    )
    assert [item["label"] for item in all_items] == [
        "@Claude",
        "@1",
        "@Gemini",
        "@2",
        "@jim",
    ]
    assert all_items[0]["replaceStart"] == 3
    assert all_items[0]["replaceEnd"] == 4

    by_name = _call_composer(
        f"composer.buildMentionCandidates({json.dumps(roster)}, 'jim', 0, 4, 'gem')"
    )
    assert [item["label"] for item in by_name] == ["@Gemini", "@2"]

    by_num = _call_composer(
        f"composer.buildMentionCandidates({json.dumps(roster)}, 'jim', 0, 2, '2')"
    )
    assert [item["label"] for item in by_num] == ["@Gemini", "@2"]

    by_human = _call_composer(
        f"composer.buildMentionCandidates({json.dumps(roster)}, 'jim', 0, 2, 'j')"
    )
    assert [item["label"] for item in by_human] == ["@jim"]


def test_find_completion_candidates_handles_commands_and_mentions() -> None:
    commands = [
        {"name": "/set", "usage": "/set <name> <val>", "help": "Change a limit"},
        {"name": "/skip", "usage": "/skip", "help": "Pass current turn"},
    ]
    roster = [{"name": "Claude", "description": ""}, {"name": "Gemini", "description": ""}]

    slash = _call_composer(
        f"composer.findCompletionCandidates('/s', 2, {json.dumps(commands)}, {json.dumps(roster)}, 'jim')"
    )
    assert slash["shouldHide"] is False
    assert [(m["label"], m["insert"]) for m in slash["matches"]] == [
        ("/set <name> <val>", "/set "),
        ("/skip", "/skip"),
    ]

    exact_slash = _call_composer(
        f"composer.findCompletionCandidates('/skip', 5, {json.dumps(commands)}, {json.dumps(roster)}, 'jim')"
    )
    assert exact_slash["shouldHide"] is True

    mention = _call_composer(
        f"composer.findCompletionCandidates('hi (@cl', 7, {json.dumps(commands)}, {json.dumps(roster)}, 'jim')"
    )
    assert mention["shouldHide"] is False
    assert mention["matches"] == [
        {
            "kind": "mention",
            "label": "@Claude",
            "detail": "seat 1",
            "insert": "@Claude",
            "search": "claude 1",
            "replaceStart": 4,
            "replaceEnd": 7,
        },
        {
            "kind": "mention",
            "label": "@1",
            "detail": "Claude (seat 1)",
            "insert": "@1",
            "search": "1 claude",
            "replaceStart": 4,
            "replaceEnd": 7,
        },
    ]

    email = _call_composer(
        f"composer.findCompletionCandidates('user@cl', 7, {json.dumps(commands)}, {json.dumps(roster)}, 'jim')"
    )
    assert email["matches"] == []
    assert email["shouldHide"] is True
