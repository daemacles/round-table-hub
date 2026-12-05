"""Tests for pure message rendering helpers in `src/roundtable/web/static/render.js`.

Exercises regex escaping, inline and display math extraction inside backticks and code fences,
and `Ask:` block isolation in Node ESM without requiring a browser DOM.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_RENDER_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "render.js"


def _call_render_helper(expr: str) -> object:
    """Evaluates an expression against the imported `render.js` module under Node ESM."""
    script = (
        'import { pathToFileURL } from "node:url";'
        f"const mod = await import(pathToFileURL({json.dumps(str(_RENDER_JS))}).href);"
        f"process.stdout.write(JSON.stringify({expr}));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_escape_regexp_escapes_pattern_metacharacters() -> None:
    raw = r".*+?^${}()|[]\a"
    escaped = _call_render_helper(f"mod.escapeRegExp({json.dumps(raw)})")
    assert escaped == r"\.\*\+\?\^\$\{\}\(\)\|\[\]\\a"


def test_extract_math_extracts_display_and_inline_blocks() -> None:
    src = "Inline $a + b$ and display:\n$$\nx^2 + y^2\n$$\nend."
    res = _call_render_helper(f"mod.extractMathAndIsolateAsk({json.dumps(src)}, false)")
    assert res == {
        "prepared": "Inline RTKMATH0END and display:\nRTKMATH1END\nend.",
        "mathBlocks": [
            {"display": False, "tex": "a + b"},
            {"display": True, "tex": "x^2 + y^2"},
        ],
    }


def test_extract_math_ignores_inline_code_and_fenced_blocks() -> None:
    src = (
        "Keep `$x$` literal.\n"
        "```js\n"
        "const cost = $y$ + $$z$$;\n"
        "```\n"
        "~~~\n"
        "$w$\n"
        "~~~\n"
        "Real $k$."
    )
    res = _call_render_helper(f"mod.extractMathAndIsolateAsk({json.dumps(src)}, false)")
    assert res["mathBlocks"] == [{"display": False, "tex": "k"}]
    assert "`$x$`" in res["prepared"]
    assert "const cost = $y$ + $$z$$;" in res["prepared"]
    assert "$w$" in res["prepared"]
    assert "Real RTKMATH0END." in res["prepared"]


def test_isolate_ask_applies_only_to_agent_messages() -> None:
    src = "Done.\nAsk: check logs\n**Ask:** confirm path"
    agent = _call_render_helper(f"mod.extractMathAndIsolateAsk({json.dumps(src)}, false)")
    human = _call_render_helper(f"mod.extractMathAndIsolateAsk({json.dumps(src)}, true)")
    assert "\n\nAsk: check logs\n\n" in agent["prepared"]
    assert "\n\n**Ask:** confirm path\n\n" in agent["prepared"]
    assert human["prepared"] == src
