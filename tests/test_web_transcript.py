"""Tests for pure transcript section, hash parsing, and regex filter helpers in `transcript.js`.

Drives `parseHashSeq`, `parseCollapsedSectionIds`, `formatSectionLabel`, and
`compileTranscriptFilter` under Node ESM without requiring browser storage or DOM APIs.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_TRANSCRIPT_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "transcript.js"


def _call_transcript_helper(expr: str) -> object:
    """Evaluates an expression against `transcript.js` under Node ESM."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_TRANSCRIPT_JS))}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_parse_hash_seq_accepts_positive_integers_only() -> None:
    cases = _call_transcript_helper(
        "["
        "mod.parseHashSeq('#1'),"
        "mod.parseHashSeq(' #42 '),"
        "mod.parseHashSeq('#0'),"
        "mod.parseHashSeq('#-1'),"
        "mod.parseHashSeq('#abc'),"
        "mod.parseHashSeq(''),"
        "mod.parseHashSeq(null)"
        "]"
    )
    assert cases == [1, 42, None, None, None, None, None]


def test_parse_collapsed_section_ids_filters_and_recovers() -> None:
    valid = _call_transcript_helper(
        'mod.parseCollapsedSectionIds(\'["sec-0", 99, "sec-12", null]\')'
    )
    empty = _call_transcript_helper("mod.parseCollapsedSectionIds(null)")
    corrupt = _call_transcript_helper(
        "(() => {"
        "const origWarn = console.warn; console.warn = () => {};"
        "try { return mod.parseCollapsedSectionIds('{bad'); }"
        "finally { console.warn = origWarn; }"
        "})()"
    )
    assert valid == ["sec-0", "sec-12"]
    assert empty == []
    assert corrupt == []


def test_format_section_label_formats_prefix_counts_and_state() -> None:
    labels = _call_transcript_helper(
        "["
        "mod.formatSectionLabel({ prefix: 'Opening messages', count: 1 }, false),"
        "mod.formatSectionLabel({ prefix: 'Opening messages', count: 3 }, true),"
        "mod.formatSectionLabel({ prefix: '', count: 2 }, false),"
        "mod.formatSectionLabel({ prefix: '', count: 1 }, true)"
        "]"
    )
    assert labels == [
        "▾ Opening messages (1 entry)",
        "▸ Opening messages (3 entries) — collapsed",
        "▾ 2 entries between bookmarks",
        "▸ 1 entry between bookmarks — collapsed",
    ]


def test_compile_transcript_filter_supports_regex_brace_alternation_and_errors() -> None:
    res = _call_transcript_helper(
        "(() => {"
        "const empty = mod.compileTranscriptFilter('   ');"
        "const brace = mod.compileTranscriptFilter('{error,fail}');"
        "const quant = mod.compileTranscriptFilter('a{2,4}b');"
        "const bad = mod.compileTranscriptFilter('[unclosed');"
        "return {"
        "emptyNull: empty.regex === null && empty.error === '',"
        "braceMatchesError: Boolean(brace.regex && brace.regex.test('Syntax ERROR here')),"
        "braceMatchesFail: Boolean(brace.regex && brace.regex.test('test failed')),"
        "braceSkipsOk: Boolean(brace.regex && brace.regex.test('all passed')),"
        "quantMatches: Boolean(quant.regex && quant.regex.test('caaab')),"
        "quantSkips: Boolean(quant.regex && quant.regex.test('cab')),"
        "badNull: bad.regex === null && Boolean(bad.error)"
        "};"
        "})()"
    )
    assert res == {
        "emptyNull": True,
        "braceMatchesError": True,
        "braceMatchesFail": True,
        "braceSkipsOk": False,
        "quantMatches": True,
        "quantSkips": False,
        "badNull": True,
    }
