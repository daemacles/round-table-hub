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


def test_build_msg_recipient_candidates_lists_seats_without_at() -> None:
    roster = [
        {"name": "Claude", "description": "reviewer"},
        {"name": "Gemini", "description": ""},
    ]
    all_items = _call_composer(
        f"composer.buildMsgRecipientCandidates({json.dumps(roster)}, 5, 5, '')"
    )
    assert [item["label"] for item in all_items] == ["Claude", "Gemini"]
    assert all(not item["label"].startswith("@") for item in all_items)
    assert all(item["insert"] == item["label"] for item in all_items)
    assert all_items[0]["detail"] == "seat 1 — reviewer"
    assert all_items[1]["detail"] == "seat 2"
    filtered = _call_composer(
        f"composer.buildMsgRecipientCandidates({json.dumps(roster)}, 5, 7, 'gem')"
    )
    assert [item["label"] for item in filtered] == ["Gemini"]


def test_find_completion_candidates_offers_msg_recipients() -> None:
    roster = [{"name": "Claude", "description": ""}, {"name": "Gemini", "description": ""}]
    after_cmd = _call_composer(
        f"composer.findCompletionCandidates('/msg ', 5, [], {json.dumps(roster)}, 'jim')"
    )
    assert after_cmd["shouldHide"] is False
    assert [m["label"] for m in after_cmd["matches"]] == ["Claude", "Gemini"]
    assert after_cmd["matches"][0]["replaceStart"] == 5
    assert after_cmd["matches"][0]["replaceEnd"] == 5

    partial = _call_composer(
        f"composer.findCompletionCandidates('/msg cl', 7, [], {json.dumps(roster)}, 'jim')"
    )
    assert [m["label"] for m in partial["matches"]] == ["Claude"]
    assert partial["matches"][0]["replaceStart"] == 5

    exact = _call_composer(
        f"composer.findCompletionCandidates('/msg Claude', 11, [], {json.dumps(roster)}, 'jim')"
    )
    assert exact["shouldHide"] is True

    in_message = _call_composer(
        f"composer.findCompletionCandidates('/msg Claude hello', 17, [], {json.dumps(roster)}, 'jim')"
    )
    assert in_message["shouldHide"] is True

    still_commands = _call_composer(
        f"composer.findCompletionCandidates('/ms', 3, [{{\"name\": \"/msg\", \"usage\": \"/msg <seat> <text>\"}}], {json.dumps(roster)}, 'jim')"
    )
    assert [(m["label"], m["insert"]) for m in still_commands["matches"]] == [
        ("/msg <seat> <text>", "/msg ")
    ]


# ----- Attaching an image (Jim, entry 3713; docs/plans/SPEC.md "Images in posts") -----


def test_an_attached_image_gets_a_name_the_media_route_accepts() -> None:
    assert _call_composer('composer.mediaUploadName("chart.png", "k3x")') == (
        "chart-k3x.png"
    )
    assert _call_composer('composer.mediaUploadName("My Photo (1).JPEG", "k3x")') == (
        "My-Photo-1-k3x.jpeg"
    )


def test_a_name_with_nothing_readable_falls_back_to_image() -> None:
    assert (
        _call_composer('composer.mediaUploadName("…….webp", "a1")') == "image-a1.webp"
    )
    assert _call_composer('composer.mediaUploadName(".gif", "a1")') == "image-a1.gif"


def test_a_long_name_stays_inside_the_routes_length_limit() -> None:
    name = _call_composer(f'composer.mediaUploadName("{"x" * 300}.png", "lzz9k2a")')
    assert isinstance(name, str)
    assert len(name.removesuffix(".png")) <= 100


def test_a_file_that_is_not_a_stored_image_type_gets_no_name() -> None:
    assert _call_composer('composer.mediaUploadName("chart.svg", "a1")') is None
    assert _call_composer('composer.mediaUploadName("notes", "a1")') is None
