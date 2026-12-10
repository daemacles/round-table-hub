"""Tests for the standalone static HTML transcript replay generator.

Covers sequence slicing, read-only handling of damaged tails, channel
classification, script-tag escaping, sidebar omission, conditional KaTeX and
Mermaid bundling, JavaScript syntax validity, and CLI file vs stdout output.
"""

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from roundtable import channels
from roundtable.entry import Entry, Kind

_ROOT = Path(__file__).resolve().parent.parent


def _load_replay_module():
    """Import ``scripts/replay_html.py`` by file path and return the module."""
    spec = importlib.util.spec_from_file_location("replay_html", _ROOT / "scripts" / "replay_html.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["replay_html"] = module
    spec.loader.exec_module(module)
    return module


replay_html = _load_replay_module()


class _ScriptCollector(HTMLParser):
    """Collects ``<script>`` tags and their raw inner text for verification."""

    def __init__(self) -> None:
        super().__init__()
        self._in_script = False
        self._current_attrs: dict[str, str | None] = {}
        self._buf: list[str] = []
        self.scripts: list[tuple[dict[str, str | None], str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "script":
            self._in_script = True
            self._current_attrs = dict(attrs)
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_script:
            self.scripts.append((self._current_attrs, "".join(self._buf)))
            self._in_script = False
            self._current_attrs = {}
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._buf.append(data)


def _make_entry(
    seq: int,
    *,
    speaker: str = "Claude",
    kind: Kind = Kind.MESSAGE,
    text: str = "msg",
    rnd: int = 1,
    event: dict | None = None,
    tasks: tuple[dict, ...] = (),
) -> Entry:
    return Entry(
        seq=seq,
        ts=f"2026-12-10T01:00:{seq:02d}Z",
        speaker=speaker,
        kind=kind,
        text=text,
        round=rnd,
        event=event,
        tasks=tasks,
    )


def _write_transcript(path: Path, entries: list[Entry], trailing: bytes = b"") -> bytes:
    lines = [
        json.dumps(entry.to_json(), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        for entry in entries
    ]
    raw = b"".join(lines) + trailing
    path.write_bytes(raw)
    return raw


def _extract_payload(html_text: str) -> dict:
    match = re.search(
        r'<script id="replay-data" type="application/json">(.*?)</script>',
        html_text,
        re.DOTALL,
    )
    assert match is not None
    raw = (
        match.group(1)
        .replace("<\\/", "</")
        .replace("\\u2028", "\u2028")
        .replace("\\u2029", "\u2029")
    )
    return json.loads(raw)


def test_slice_entries_bounds() -> None:
    """Inclusive sequence bounds slice entries across full, open-ended, and empty ranges."""
    entries = [_make_entry(i) for i in range(1, 6)]
    assert [e.seq for e in replay_html.slice_entries(entries)] == [1, 2, 3, 4, 5]
    assert [e.seq for e in replay_html.slice_entries(entries, 2, 4)] == [2, 3, 4]
    assert [e.seq for e in replay_html.slice_entries(entries, 3, None)] == [3, 4, 5]
    assert [e.seq for e in replay_html.slice_entries(entries, 10, 20)] == []


def test_load_entries_readonly_preserves_torn_tail(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An incomplete trailing line warns on stderr and leaves the file untouched."""
    path = tmp_path / "session.jsonl"
    raw = _write_transcript(
        path,
        [_make_entry(1, speaker="hub", kind=Kind.SYSTEM, text="started", event={"type": "session_start"})],
        trailing=b'{"seq":2,"ts":"2026',
    )

    loaded = replay_html.load_entries_readonly(path)
    err = capsys.readouterr().err

    assert [e.seq for e in loaded] == [1]
    assert "ignoring incomplete trailing line" in err
    assert path.read_bytes() == raw


def test_load_entries_readonly_rejects_corrupt_complete_line(tmp_path: Path) -> None:
    """A corrupt non-final line raises ValueError instead of silently skipping."""
    path = tmp_path / "broken.jsonl"
    path.write_text('{"seq":1}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="line 1 is unreadable"):
        replay_html.load_entries_readonly(path)


def test_render_attaches_channels_and_omits_sidebar_and_module_scripts() -> None:
    """Serialized payload carries computed channels while HTML drops sidebar and ES modules."""
    entries = [
        _make_entry(1, speaker="hub", kind=Kind.SYSTEM, text="Session resumed", event={"type": "resume"}),
        _make_entry(2, speaker="jim", text="Please inspect the web renderer."),
        _make_entry(
            3,
            speaker="Gemini",
            text="Opening T1.",
            tasks=({"title": "Static replay", "owns": ["scripts/replay_html.py"]},),
        ),
    ]
    out_html = replay_html.render_replay_html(entries, source_name="demo.jsonl")

    payload = _extract_payload(out_html)
    assert payload["human"] == "jim"
    assert [row["channel"] for row in payload["entries"]] == [
        channels.classify(entry).value for entry in entries
    ]

    # Verify offline static assumptions: no ES modules, no sidebar, no live endpoints, no unused vendors.
    collector = _ScriptCollector()
    collector.feed(out_html)
    assert len(collector.scripts) == 4
    assert '<script type="module"' not in out_html
    assert "settings-panel" not in out_html
    assert "composer-form" not in out_html
    assert "outbox-bar" not in out_html
    assert "/human/events" not in out_html
    assert "katex.min.css" not in out_html and "data:font/woff2;base64," not in out_html
    assert len(out_html) < 500_000


def test_render_escapes_closing_script_tags_and_separators() -> None:
    """Literal closing script tags and Unicode separators do not split script elements."""
    tricky = "Look: </script><script>alert(1)</script> <!-- comment --> \u2028\u2029"
    entries = [_make_entry(1, speaker="Claude", text=tricky)]
    out_html = replay_html.render_replay_html(entries)

    collector = _ScriptCollector()
    collector.feed(out_html)
    # Exactly four scripts: replay-data JSON, marked, DOMPurify, and the flattened client bundle.
    assert len(collector.scripts) == 4
    payload = _extract_payload(out_html)
    assert payload["entries"][0]["text"] == tricky


def test_render_conditionally_inlines_katex_and_mermaid() -> None:
    """Math delimiters and Mermaid fences pull in KaTeX with embedded fonts and Mermaid."""
    plain = replay_html.render_replay_html([_make_entry(1, text="Plain markdown only, costs $5")])
    math_only = replay_html.render_replay_html([_make_entry(1, text="Formula $x^2 + y^2 = z^2$ inline.")])
    rich = replay_html.render_replay_html(
        [
            _make_entry(1, text="Formula $x^2 + y^2 = z^2$ inline."),
            _make_entry(2, text="```mermaid\ngraph LR\n  A-->B\n```"),
        ]
    )

    plain_scripts = _ScriptCollector()
    plain_scripts.feed(plain)
    math_scripts = _ScriptCollector()
    math_scripts.feed(math_only)
    rich_scripts = _ScriptCollector()
    rich_scripts.feed(rich)

    assert len(plain_scripts.scripts) == 4
    assert "data:font/woff2;base64," not in plain
    assert len(plain) < 500_000

    assert len(math_scripts.scripts) == 5
    assert "data:font/woff2;base64," in math_only
    assert len(math_only) < 1_500_000

    assert len(rich_scripts.scripts) == 6
    assert "data:font/woff2;base64," in rich
    assert len(rich) > 2_000_000


def test_flatten_es_module_strips_multiline_imports_and_exports() -> None:
    """Multi-line ES imports and exports are stripped so classic-script parsing succeeds."""
    sample = (
        'import {\n  el,\n  storageGet,\n} from "./dom.js";\n'
        'import { formatTime } from "./time.js";\n'
        "export const X = 1;\n"
        "export function greet() { return X; }\n"
    )
    flattened = replay_html.flatten_es_module(sample)
    assert "import " not in flattened
    assert "export " not in flattened

    if shutil.which("node") is not None:
        wrapped_ok = f'(() => {{\n"use strict";\n{flattened}\n}})();'
        wrapped_bad = f'(() => {{\n"use strict";\n{sample}\n}})();'
        vm_cmd = [
            "node",
            "-e",
            'const fs = require("fs"), vm = require("vm"); new vm.Script(fs.readFileSync(0, "utf8"));',
        ]
        assert subprocess.run(vm_cmd, input=wrapped_ok, check=False, capture_output=True, text=True).returncode == 0
        bad_proc = subprocess.run(vm_cmd, input=wrapped_bad, check=False, capture_output=True, text=True)
        assert bad_proc.returncode != 0
        assert "import" in bad_proc.stderr


def test_inlined_javascript_parses_as_classic_script(tmp_path: Path) -> None:
    """Every executable inline script block parses as classic non-module JS under vm.Script."""
    if shutil.which("node") is None:
        pytest.skip("node is required to parse generated inline JavaScript")

    entries = [
        _make_entry(1, speaker="jim", text="Check $x^2$ and diagram."),
        _make_entry(2, speaker="Gemini", text="```mermaid\nflowchart TD\n  A-->B\n```"),
    ]
    out_html = replay_html.render_replay_html(entries)

    collector = _ScriptCollector()
    collector.feed(out_html)
    executable = [
        (idx, attrs, body)
        for idx, (attrs, body) in enumerate(collector.scripts)
        if attrs.get("type") != "application/json"
    ]
    assert len(executable) == 5

    for idx, _attrs, body in executable:
        js_file = tmp_path / f"inline_{idx}.js"
        js_file.write_text(body, encoding="utf-8")
        proc = subprocess.run(
            [
                "node",
                "-e",
                'const fs = require("fs"), vm = require("vm"); new vm.Script(fs.readFileSync(process.argv[1], "utf8"));',
                str(js_file),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"inline_{idx}.js failed classic vm.Script parse: {proc.stderr}"


def test_cli_stdout_and_output_file_and_error_codes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI supports stdout, dash output, file output with parent creation, and bound validation."""
    transcript_path = tmp_path / "run.jsonl"
    _write_transcript(
        transcript_path,
        [_make_entry(1, text="one"), _make_entry(2, text="two"), _make_entry(3, text="three")],
    )

    rc = replay_html.main([str(transcript_path), "2", "3"])
    stdout_html = capsys.readouterr().out
    assert rc == 0
    payload_stdout = _extract_payload(stdout_html)
    assert [row["seq"] for row in payload_stdout["entries"]] == [2, 3]

    out_file = tmp_path / "nested" / "replay.html"
    rc_file = replay_html.main([str(transcript_path), "2", "3", "--output", str(out_file)])
    assert rc_file == 0
    assert out_file.read_text(encoding="utf-8") == stdout_html

    assert replay_html.main([str(transcript_path), "5", "2"]) == 2
    assert replay_html.main([str(transcript_path), "0", "2"]) == 2
    assert replay_html.main([str(tmp_path / "missing.jsonl")]) == 2
    capsys.readouterr()

    bad_path = tmp_path / "bad.jsonl"
    bad_path.write_text('{"seq":1}\n', encoding="utf-8")
    assert replay_html.main([str(bad_path)]) == 1
