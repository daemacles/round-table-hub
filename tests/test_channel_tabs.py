"""Channel tabs in the web client: which entries a tab and the text filter leave visible.

Jim asked to read design threads without task and hub chatter (transcript of 2026-12-07,
entry 5684, item 4; design at 5694). The hub sends each entry's channel; the page's tabs
show one channel, and the regex filter still narrows within it. These tests drive the
pure rule in `transcript.js` under Node and check the page offers one tab per channel.
"""

import json
import subprocess
from pathlib import Path

from roundtable.channels import Channel

_STATIC = (
    Path(__file__).resolve().parent.parent / "src" / "roundtable" / "web" / "static"
)


def _eval(expr: str) -> object:
    """Evaluates an expression against `transcript.js` under Node ESM."""
    path = json.dumps(str(_STATIC / "transcript.js"))
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({path}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_the_tabs_are_all_plus_one_per_hub_channel() -> None:
    tabs = _eval("mod.CHANNEL_TABS")
    assert tabs == ["all", *[c.value for c in Channel]]
    page = (_STATIC / "index.html").read_text()
    for tab in tabs:
        assert f'data-channel-tab="{tab}"' in page


def test_a_tab_shows_only_its_channel_and_all_shows_every_channel() -> None:
    got = _eval(
        "["
        "mod.entryVisible('work', 'work', null, 'x'),"
        "mod.entryVisible('ops', 'work', null, 'x'),"
        "mod.entryVisible('discussion', 'discussion', null, 'x'),"
        "mod.entryVisible('ops', 'all', null, 'x'),"
        "mod.entryVisible('work', 'all', null, 'x')"
        "]"
    )
    assert got == [True, False, True, True, True]


def test_an_entry_with_no_channel_counts_as_discussion() -> None:
    # A page talking to a hub from before channels gets entries without the field.
    got = _eval(
        "[mod.entryVisible(undefined, 'discussion', null, 'x'),"
        " mod.entryVisible(undefined, 'work', null, 'x')]"
    )
    assert got == [True, False]


def test_the_text_filter_narrows_within_the_selected_channel() -> None:
    got = _eval(
        "["
        "mod.entryVisible('work', 'work', /t255/i, 'claimed T255'),"
        "mod.entryVisible('work', 'work', /t255/i, 'claimed T256'),"
        "mod.entryVisible('ops', 'work', /t255/i, 'T255 restart'),"
        "mod.entryVisible('ops', 'all', /t255/i, 'T255 restart')"
        "]"
    )
    assert got == [True, False, False, True]


def test_a_global_regex_matches_every_entry_not_every_other_one() -> None:
    # A regex with the g flag keeps its position between tests; each call must reset it.
    got = _eval(
        "(() => { const r = /a/g;"
        " return [1, 2, 3].map(() => mod.entryVisible('work', 'all', r, 'a')); })()"
    )
    assert got == [True, True, True]
