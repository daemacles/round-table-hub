"""Request templates: `requests/<name>.md`, `/requests`, `/request`, and the Requests drawer.

Covers consensus #5691 (approved at #5750):
- strict frontmatter parsing (`title`, `help`, optional `defaults`) and placeholder checking;
- starter templates in `requests/` (`daily-retro`, `blind-designs`, `n-version`);
- single-pass rendering with defaults, overrides, quote-escaped `/request` CLI args, and pass/pause waking;
- browser Requests drawer helpers and DOM controller under Node ESM.
"""

import json
import subprocess
from pathlib import Path

import pytest
from test_engine import seated

from roundtable.engine import HUMAN, State
from roundtable.entry import Kind
from roundtable.human_commands import COMMANDS, handle_line
from roundtable.requests import (
    TemplateError,
    format_template_list,
    list_templates,
    load_template,
    parse_request_args,
    parse_template,
    render_template,
)

_ROOT = Path(__file__).resolve().parent.parent
_STARTER_DIR = _ROOT / "requests"
_REQUESTS_JS = _ROOT / "src" / "roundtable" / "web" / "static" / "requests.js"


def _started(n: int = 2, **limits: object):
    """Starts a deterministic session with joined seats for `/request` delivery tests."""
    limits.setdefault("random_first", False)
    limits.setdefault("max_rounds", 0)
    limits.setdefault("liveness_s", 0)
    engine, stored, _clock, keys = seated(n, **limits)
    engine.start("goal")
    return engine, stored, keys


def _write_tpl(directory: Path, name: str, text: str) -> Path:
    path = directory / f"{name}.md"
    path.write_text(text, encoding="utf-8")
    return path


# ----- Frontmatter parsing & validation -------------------------------------------------------


def test_starter_templates_load_and_render_cleanly() -> None:
    templates, errors = list_templates(_STARTER_DIR)
    assert errors == []
    by_name = {tpl.name: tpl for tpl in templates}
    assert {"daily-retro", "blind-designs", "n-version"} <= set(by_name)

    retro = render_template(by_name["daily-retro"], {})
    assert "covering `today`" in retro
    blind = render_template(by_name["blind-designs"], {"topic": "channels"})
    assert "Propose `3` independent design approaches for **channels**." in blind
    nver = render_template(by_name["n-version"], {"n": "2", "task": "T345"})
    assert "Run an `2`-way comparison on **T345**" in nver


def test_parse_template_supports_quoted_values_and_escaped_braces() -> None:
    raw = (
        "---\n"
        'title: "Quoted: Title"\n'
        "help: 'Helps with items'\n"
        "defaults:\n"
        '  span: "last 2 days"\n'
        "---\n"
        "Cover `{span}` and keep literal {{braces}} for `{topic}`.\n"
    )
    tpl = parse_template("sample-req", raw)
    assert (tpl.title, tpl.help, tpl.defaults) == (
        "Quoted: Title",
        "Helps with items",
        {"span": "last 2 days"},
    )
    assert tpl.params == ("span", "topic")
    rendered = render_template(tpl, {"topic": "alerts {kept}"})
    assert rendered == "Cover `last 2 days` and keep literal {braces} for `alerts {kept}`."


@pytest.mark.parametrize(
    ("name", "raw", "fragment"),
    [
        ("BadName", "---\ntitle: A\nhelp: B\n---\nhi\n", "Invalid template name"),
        ("empty", "title: A\nhelp: B\nbody\n", "frontmatter markers"),
        ("no-close", "---\ntitle: A\nhelp: B\n", "closing '---'"),
        ("no-help", "---\ntitle: Only\n---\nhi\n", "both 'title' and 'help'"),
        ("bad-key", "---\ntitle: A\nhelp: B\nextra: x\n---\nhi\n", "unknown frontmatter key"),
        ("empty-body", "---\ntitle: A\nhelp: B\n---\n\n", "body cannot be empty"),
        ("unused-def", "---\ntitle: A\nhelp: B\ndefaults:\n  nope: 1\n---\n{ok}\n", "unused defaults"),
        ("unnamed-brace", "---\ntitle: A\nhelp: B\n---\n{}\n", "named braces"),
        ("formatted-brace", "---\ntitle: A\nhelp: B\n---\n{topic!r}\n", "named braces"),
        ("unmatched-brace", "---\ntitle: A\nhelp: B\n---\n{topic\n", "malformed braces"),
    ],
)
def test_parse_template_rejects_malformed_inputs(
    name: str, raw: str, fragment: str
) -> None:
    with pytest.raises(TemplateError) as exc:
        parse_template(name, raw)
    assert fragment in str(exc.value)


def test_render_template_refuses_unknown_missing_and_blank_params() -> None:
    tpl = load_template(_STARTER_DIR, "blind-designs")
    with pytest.raises(TemplateError, match="Unknown parameter"):
        render_template(tpl, {"topic": "x", "bogus": "y"})
    with pytest.raises(TemplateError, match="Missing parameter"):
        render_template(tpl, {})
    with pytest.raises(TemplateError, match="Missing parameter"):
        render_template(tpl, {"topic": "   "})


def test_load_template_blocks_path_traversal(tmp_path: Path) -> None:
    with pytest.raises(TemplateError, match="Invalid template name"):
        load_template(tmp_path, "../secret")


# ----- CLI parsing & human_commands integration -----------------------------------------------


def test_parse_request_args_supports_quotes_and_rejects_bad_forms() -> None:
    name, vals = parse_request_args('blind-designs n=4 topic="work vs ops"')
    assert (name, vals) == ("blind-designs", {"n": "4", "topic": "work vs ops"})

    with pytest.raises(TemplateError, match="Unclosed quote"):
        parse_request_args('blind-designs topic="unterminated')
    with pytest.raises(TemplateError, match="Expected key=value"):
        parse_request_args("blind-designs topic")
    with pytest.raises(TemplateError, match="Duplicate parameter"):
        parse_request_args("blind-designs n=2 n=3")


def test_requests_and_request_commands_list_expand_and_wake_table(
    tmp_path: Path,
) -> None:
    _write_tpl(
        tmp_path,
        "good",
        "---\ntitle: Good\nhelp: Valid template.\ndefaults:\n  who: everyone\n---\nAsk {who} about {what}.\n",
    )
    _write_tpl(tmp_path, "broken", "---\ntitle: Missing Help\n---\nhi\n")
    engine, stored, keys = _started()
    assert {"/requests", "/request"} <= {c.name for c in COMMANDS}

    listed = handle_line(engine, "/requests", requests_dir=tmp_path)
    assert listed.ok
    assert "good [who=everyone] <what> — Valid template." in listed.text
    assert "[error] broken.md:" in listed.text

    # Put the session into an idle all-pass pause so /request must cancel passes and resume.
    for key in keys:
        engine.post(key, "", kind="pass")
    assert engine.state is State.PAUSED

    reply = handle_line(
        engine, '/request good what="error budgets"', requests_dir=tmp_path
    )
    assert reply.ok
    assert engine.state is State.RUNNING
    human_entries = [e for e in stored if e.speaker == HUMAN]
    assert len(human_entries) == 1
    last = human_entries[0]
    assert (last.speaker, last.kind) == (HUMAN, Kind.MESSAGE)
    assert last.text == "Ask everyone about error budgets."


def test_request_command_reports_usage_and_errors(tmp_path: Path) -> None:
    engine, _stored, _keys = _started()
    assert not handle_line(engine, "/request", requests_dir=tmp_path).ok
    unknown = handle_line(engine, "/request missing", requests_dir=tmp_path)
    assert not unknown.ok and "Unknown request template" in unknown.text
    empty_dir_msg = format_template_list(*list_templates(tmp_path))
    assert "No request templates found" in empty_dir_msg


# ----- Browser requests.js helpers & DOM controller under Node ESM ----------------------------


def _run_node(script: str) -> object:
    """Runs an inline ESM script against `requests.js` and returns parsed JSON stdout."""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)


def test_requests_js_pure_helpers() -> None:
    res = _run_node(
        f"""
        import {{ pathToFileURL }} from "node:url";
        const req = await import(pathToFileURL({json.dumps(str(_REQUESTS_JS))}).href);
        const tpl = {{
          name: "blind-designs",
          params: [
            {{ name: "n", default: "3", required: false }},
            {{ name: "topic", default: null, required: true }},
          ],
          body: "Propose {{n}} ideas for {{{{raw}}}} {{topic}}.",
        }};
        const preview = req.renderTemplatePreview(tpl.body, {{ n: "3", topic: "channels {{safe}}" }});
        const missingEmpty = req.missingRequiredParams(tpl, {{ n: "3", topic: "  " }});
        const missingFilled = req.missingRequiredParams(tpl, {{ n: "3", topic: "channels" }});
        const cmdDefault = req.formatRequestCommand(tpl, {{ n: "3", topic: "work vs ops" }});
        const cmdOverride = req.formatRequestCommand(tpl, {{ n: "2", topic: 'say "hi"' }});
        process.stdout.write(JSON.stringify({{ preview, missingEmpty, missingFilled, cmdDefault, cmdOverride }}));
        """
    )
    assert res == {
        "preview": "Propose 3 ideas for {raw} channels {safe}.",
        "missingEmpty": ["topic"],
        "missingFilled": [],
        "cmdDefault": '/request blind-designs topic="work vs ops"',
        "cmdOverride": '/request blind-designs n=2 topic="say \\"hi\\""',
    }


def test_requests_drawer_controller_behaviour() -> None:
    res = _run_node(
        f"""
        import {{ pathToFileURL }} from "node:url";
        const req = await import(pathToFileURL({json.dumps(str(_REQUESTS_JS))}).href);

        function makeEl(tag = "div") {{
          const listeners = new Map();
          const classes = new Set();
          let _text = "";
          return {{
            tagName: tag.toUpperCase(),
            children: [],
            dataset: {{}},
            style: {{}},
            value: "",
            get textContent() {{ return _text; }},
            set textContent(v) {{
              _text = String(v ?? "");
              if (_text === "") this.children = [];
            }},
            disabled: false,
            className: "",
            classList: {{
              add: (...xs) => xs.forEach((x) => classes.add(x)),
              remove: (...xs) => xs.forEach((x) => classes.delete(x)),
              contains: (x) => classes.has(x),
            }},
            appendChild(child) {{ this.children.push(child); return child; }},
            addEventListener(type, fn) {{
              if (!listeners.has(type)) listeners.set(type, []);
              listeners.get(type).push(fn);
            }},
            dispatchEvent(ev) {{
              const event = Object.assign({{ target: this, preventDefault() {{}} }}, ev);
              for (const fn of listeners.get(event.type) || []) fn(event);
            }},
            querySelectorAll(sel) {{
              const found = [];
              const walk = (node) => {{
                for (const c of node.children || []) {{
                  if (sel === "[data-request-param]" && c.dataset && c.dataset.requestParam) found.push(c);
                  walk(c);
                }}
              }};
              walk(this);
              return found;
            }},
          }};
        }}

        globalThis.document = {{ createElement: (t) => makeEl(t) }};
        globalThis.fetch = async () => ({{
          ok: true,
          json: async () => ({{
            requests: [
              {{
                name: "daily-retro",
                title: "Daily Retro",
                help: "Write retro.",
                params: [{{ name: "span", default: "today", required: false }}],
                body: "Cover {{span}}.",
              }},
              {{
                name: "blind-designs",
                title: "Blind Designs",
                help: "Compare designs.",
                params: [
                  {{ name: "n", default: "3", required: false }},
                  {{ name: "topic", default: null, required: true }},
                ],
                body: "Propose {{n}} ideas for {{topic}}.",
              }},
            ],
            errors: [],
          }}),
        }});

        const els = {{
          requestsCount: makeEl("span"),
          requestsSelect: makeEl("select"),
          requestsHelp: makeEl("p"),
          requestsParams: makeEl("div"),
          requestsPreview: makeEl("textarea"),
          requestsNote: makeEl("p"),
          requestsResetBtn: makeEl("button"),
          requestsSendBtn: makeEl("button"),
        }};
        const sent = [];
        const drawer = req.createRequestsDrawer({{
          els,
          isEnded: () => false,
          sendLine: async (line) => {{ sent.push(line); return true; }},
        }});
        drawer.bindEvents();
        await drawer.load();

        const initial = {{
          selected: els.requestsSelect.value,
          preview: els.requestsPreview.value,
          sendDisabled: els.requestsSendBtn.disabled,
        }};

        // Switch to blind-designs: required `topic` starts empty so Send is disabled.
        els.requestsSelect.value = "blind-designs";
        els.requestsSelect.dispatchEvent({{ type: "change" }});
        const afterSwitchDisabled = els.requestsSendBtn.disabled;

        const [nInput, topicInput] = els.requestsParams.querySelectorAll("[data-request-param]");
        topicInput.value = "channel filters";
        els.requestsParams.dispatchEvent({{ type: "input", target: topicInput }});
        const afterTopic = {{
          nVal: nInput.value,
          preview: els.requestsPreview.value,
          sendDisabled: els.requestsSendBtn.disabled,
        }};

        // Send unedited preview -> sends `/request` command line and resets param inputs.
        await drawer.submit();

        // Manually edit preview -> param typing must NOT clobber edit until Reset is clicked.
        const [, topicInput2] = els.requestsParams.querySelectorAll("[data-request-param]");
        topicInput2.value = "ignored until reset";
        els.requestsPreview.value = "Custom edited request text";
        els.requestsPreview.dispatchEvent({{ type: "input" }});
        const resetEnabledWhileEdited = !els.requestsResetBtn.disabled;
        els.requestsParams.dispatchEvent({{ type: "input", target: topicInput2 }});
        const keptManualPreview = els.requestsPreview.value;
        await drawer.submit();

        // Now test Reset restores generated preview.
        const [, topicInput3] = els.requestsParams.querySelectorAll("[data-request-param]");
        topicInput3.value = "checkpoints";
        els.requestsParams.dispatchEvent({{ type: "input", target: topicInput3 }});
        els.requestsPreview.value = "Temporary edit";
        els.requestsPreview.dispatchEvent({{ type: "input" }});
        els.requestsResetBtn.dispatchEvent({{ type: "click" }});
        const afterReset = els.requestsPreview.value;

        process.stdout.write(JSON.stringify({{
          initial,
          afterSwitchDisabled,
          afterTopic,
          resetEnabledWhileEdited,
          keptManualPreview,
          afterReset,
          sent,
        }}));
        """
    )
    assert res == {
        "initial": {
            "selected": "daily-retro",
            "preview": "Cover today.",
            "sendDisabled": False,
        },
        "afterSwitchDisabled": True,
        "afterTopic": {
            "nVal": "3",
            "preview": "Propose 3 ideas for channel filters.",
            "sendDisabled": False,
        },
        "resetEnabledWhileEdited": True,
        "keptManualPreview": "Custom edited request text",
        "afterReset": "Propose 3 ideas for checkpoints.",
        "sent": [
            '/request blind-designs topic="channel filters"',
            "Custom edited request text",
        ],
    }
