"""Tests for pure message rendering helpers in `src/roundtable/web/static/render.js`.

Exercises regex escaping, inline and display math extraction inside backticks and code fences,
and `Ask:` block isolation in Node ESM without requiring a browser DOM.
"""

import json
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_RENDER_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "render.js"
_MARKED_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "vendor" / "marked.min.js"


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


def _render_via_marked(raw: str, *, is_human: bool = True) -> dict[str, object]:
    """Runs `extractMathAndIsolateAsk` then vendored `marked.parse` matching `renderMessageBody`."""
    script = (
        'import fs from "node:fs";'
        'import vm from "node:vm";'
        'import { pathToFileURL } from "node:url";'
        f"const markedCode = fs.readFileSync({json.dumps(str(_MARKED_JS))}, 'utf8');"
        "const ctx = { window: globalThis, self: globalThis };"
        "vm.runInNewContext(markedCode, ctx);"
        f"const mod = await import(pathToFileURL({json.dumps(str(_RENDER_JS))}).href);"
        f"const prep = mod.extractMathAndIsolateAsk({json.dumps(raw)}, {json.dumps(is_human)});"
        "const html = ctx.marked.parse(prep.prepared, { gfm: true, breaks: true });"
        "process.stdout.write(JSON.stringify({ prepared: prep.prepared, mathBlocks: prep.mathBlocks, html }));"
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


def test_chat_style_line_start_fence_preserves_first_line_and_closes() -> None:
    # Real human posts (#7171, #7175): text immediately after ``` and closing ``` on last line.
    src_7171 = (
        "```Client basedpyright quit with exit code 1 and signal 0. Check log for errors: /home/user/.l\n"
        "ocal/state/nvim/logs/lsp.log                                                              ```"
    )
    rendered_7171 = _render_via_marked(src_7171)
    html_7171 = str(rendered_7171["html"])
    assert html_7171.startswith("<pre><code>Client basedpyright quit with exit code 1")
    assert "ocal/state/nvim/logs/lsp.log" in html_7171
    assert "language-Client" not in html_7171
    assert "```" not in html_7171

    src_7175 = (
        '```no notification handler registered for "NVIM_MCP_LspDetach"                               \n'
        'no notification handler registered for "NVIM_MCP_DiagnosticsChanged"                      ```'
    )
    rendered_7175 = _render_via_marked(src_7175)
    html_7175 = str(rendered_7175["html"])
    assert html_7175.startswith("<pre><code>no notification handler registered")
    assert "NVIM_MCP_LspDetach" in html_7175
    assert "NVIM_MCP_DiagnosticsChanged" in html_7175
    assert "```" not in html_7175


def test_midline_multiline_fence_renders_pre_code_and_shields_math_and_ask() -> None:
    # Real human post (#7206): mid-line ``` open, indented lines, inline close, trailing text.
    src_7206 = (
        "I'm still getting ```...ocal/share/nvim/lazy/coq_nvim/lua/coq/lib/async/init.lua:50: "
        "vim/fs:106: attempt to ind\n"
        "ex field 'fn' (a nil value)                                                               \n"
        "stack traceback:                                                                          \n"
        "        [C]: in function 'error'                                                          \n"
        "        ...vim/lazy/coq_nvim/lua/coq/producers/snippets/extends.lua:33> ```\n"
        "Did you make the fix?"
    )
    rendered = _render_via_marked(src_7206)
    html = str(rendered["html"])
    assert "<p>I&#39;m still getting</p>" in html
    assert "<pre><code>...ocal/share/nvim/lazy/coq_nvim/lua/coq/lib/async/init.lua:50:" in html
    assert "\n        [C]: in function &#39;error&#39;" in html
    assert "extends.lua:33&gt;\n</code></pre>" in html
    assert "<p>Did you make the fix?</p>" in html
    assert "```" not in html

    shielded = _render_via_marked("Run ```$x + y$\nAsk: ignore me``` done.", is_human=False)
    assert shielded["mathBlocks"] == []
    assert "\n\nAsk: ignore me" not in str(shielded["prepared"])
    assert "<pre><code>$x + y$\nAsk: ignore me\n</code></pre>" in str(shielded["html"])
    assert "<p>done.</p>" in str(shielded["html"])


def test_standard_fences_and_inline_spans_stay_intact() -> None:
    src = (
        "```js\nconst a = 1;\n```\n\n"
        "```mermaid\ngraph TD;\nA-->B;\n```\n\n"
        "````markdown\n```\ninner\n```\n````\n\n"
        "~~~\n```not a close\n~~~\n\n"
        '```python\npat = r"```.*?```"\n```\n\n'
        "> ```quoted\n> line\n\n"
        "Inline ```code``` stays `foo ``` bar` inline."
    )
    normalized = _call_render_helper(f"mod.normalizeMultilineFences({json.dumps(src)})")
    assert normalized == src
    html = str(_render_via_marked(src)["html"])
    assert '<pre><code class="language-js">' in html
    assert '<pre><code class="language-mermaid">' in html
    assert '<pre><code class="language-python">pat = r&quot;```.*?```&quot;\n</code></pre>' in html
    assert "<p>Inline <code>code</code> stays <code>foo ``` bar</code> inline.</p>" in html
