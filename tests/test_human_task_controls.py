"""The human's task controls: `/create-task`, `/cancel`, and the tasks drawer that sends them.

Covers Jim's entries 5597, 5614 and 5620:

- `/create-task <title>` opens a title-only task that the ledger shows the human opened,
  that a seat can claim and give paths with `add_owns`, and that `Engine.restore`
  rebuilds; the entry acts as a human line, so it cancels passes and wakes a pause;
- `/cancel <task>` cancels an open, claimed or pushed task, ends a heads-down lease held
  on that task only, wakes an idle pause, and refuses merged, cancelled or unknown tasks;
- both refuse once the session has ended, and `handle_line` reports usage errors;
- the web drawer in `tasks.js` gives unfinished cards a reassign menu and a cancel button,
  leaves finished cards bare, sends the right command lines, keeps a menu in use from being
  rebuilt under the pointer, and clears the create box only when the hub accepts.

The drawer runs under Node with a small stand-in for the browser document, because the
project has no browser DOM library; the stand-in models only what `tasks.js` touches.
"""

import json
import subprocess
from pathlib import Path

import pytest
from test_engine import events, seated
from test_replay_equivalence import durable, restored

from roundtable.engine import HUMAN, Refusal, State
from roundtable.entry import Kind
from roundtable.human_commands import COMMANDS, handle_line
from roundtable.tasks import MAX_TITLE_CHARS

_TASKS_JS = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "roundtable"
    / "web"
    / "static"
    / "tasks.js"
)


def _started(n: int = 3, **limits: object):
    """Starts a session with n joined seats a, b, c... and deterministic turn order."""
    limits.setdefault("random_first", False)
    limits.setdefault("max_rounds", 0)
    limits.setdefault("liveness_s", 0)
    engine, stored, clock, keys = seated(n, **limits)
    engine.start("goal")
    return engine, stored, clock, keys


def _task(engine, task_id: str) -> dict:
    """Returns one task, finished or not, as the status payload shows it."""
    return next(
        engine.task_json(t)
        for t in engine.tasks(include_finished=True)
        if t.id == task_id
    )


# ----- /create-task ---------------------------------------------------------------------------


def test_create_task_opens_a_human_task_that_a_seat_claims_and_scopes() -> None:
    engine, stored, _clock, (a, _b, _c) = _started()
    reply = handle_line(engine, "/create-task  Fix   the\n flaky\ttest ")
    assert reply.ok and "T1" in reply.text
    t1 = _task(engine, "T1")
    assert (t1["title"], t1["by"], t1["status"], t1["owns"]) == (
        "Fix the flaky test",
        HUMAN,
        "open",
        [],
    )
    # The task is opened by a human line, so the transcript names the human as its author.
    (opening,) = [e for e in stored if e.tasks]
    assert (opening.speaker, opening.kind) == (HUMAN, Kind.MESSAGE)
    assert t1["seq"] == opening.seq
    engine.post(
        a,
        "taking T1",
        task_updates=[{"id": "T1", "claim": True, "add_owns": ["tests/test_x.py"]}],
    )
    t1 = _task(engine, "T1")
    assert (t1["status"], t1["claimed_by"], t1["owns"]) == (
        "claimed",
        "a",
        ["tests/test_x.py"],
    )


def test_a_created_task_survives_restore() -> None:
    engine, stored, clock, (a, _b, _c) = _started()
    assert handle_line(engine, "/create-task first job").ok
    engine.post(a, "claiming", task_updates=[{"id": "T1", "claim": True}])
    assert handle_line(engine, "/create-task second job").ok
    again = restored(stored, clock)
    assert [engine.task_json(t) for t in engine.tasks(True)] == [
        again.task_json(t) for t in again.tasks(True)
    ]
    assert durable(again, ("a", "b", "c")) == durable(engine, ("a", "b", "c"))
    # Numbering continues after a restore, so the next task does not reuse a name.
    assert "T3" in again.create_task("third job")


def test_create_task_cancels_passes_and_resumes_a_paused_table() -> None:
    engine, _stored, _clock, keys = _started()
    for key in keys:
        engine.post(key, "", kind="pass")
    assert engine.state is State.PAUSED
    assert handle_line(engine, "/create-task new work").ok
    assert engine.state is State.RUNNING
    assert engine.status().holder is not None


def test_create_task_refuses_bad_titles_and_an_ended_session() -> None:
    engine, _stored, _clock, _keys = _started()
    usage = handle_line(engine, "/create-task")
    assert not usage.ok and "Usage" in usage.text
    with pytest.raises(Refusal):
        engine.create_task(" \n\t ")
    with pytest.raises(Refusal):
        engine.create_task("x" * (MAX_TITLE_CHARS + 1))
    # Collapsing whitespace happens before the length rule, so padding does not count.
    assert "T1" in engine.create_task("y" * MAX_TITLE_CHARS + "   \n  ")
    assert len(engine.tasks()) == 1
    engine.end()
    refused = handle_line(engine, "/create-task late")
    assert not refused.ok
    assert len(engine.tasks()) == 1


# ----- /cancel --------------------------------------------------------------------------------


def test_cancel_finishes_open_claimed_and_pushed_tasks_and_keeps_the_branch() -> None:
    engine, stored, _clock, (a, _b, _c) = _started()
    engine.post(
        a,
        "three tasks",
        tasks=[
            {"title": "open one", "owns": ["o.py"]},
            {"title": "claimed one", "owns": ["c.py"], "claim": True},
            {
                "title": "pushed one",
                "owns": ["p.py"],
                "claim": True,
                "branch": "agents/p",
            },
        ],
    )
    assert [_task(engine, t)["status"] for t in ("T1", "T2", "T3")] == [
        "open",
        "claimed",
        "pushed",
    ]
    for task_id in ("T1", "t2", "T3"):
        reply = handle_line(engine, f"/cancel {task_id}")
        assert reply.ok, reply.text
    assert [_task(engine, t)["status"] for t in ("T1", "T2", "T3")] == ["cancelled"] * 3
    assert _task(engine, "T3")["branch"] == "agents/p"
    assert engine.tasks() == []
    assert [e.event["from"] for e in events(stored, "task_cancelled")] == [
        None,
        "a",
        "a",
    ]


def test_cancel_ends_only_that_tasks_lease_wakes_the_pause_and_replays() -> None:
    engine, stored, clock, (a, b, c) = _started()
    engine.post(
        a,
        "two tasks",
        tasks=[
            {"title": "one", "owns": ["a.py"], "claim": True, "heads_down": True},
            {"title": "two", "owns": ["b.py"], "claim": True},
        ],
    )
    # The lease is on T1, so cancelling a's other task leaves it running.
    assert handle_line(engine, "/cancel T2").ok
    assert engine.heads_down_until("a") is not None
    # With a heads down, the other two passing leaves no one free to speak.
    engine.post(b, "", kind="pass")
    engine.post(c, "", kind="pass")
    assert engine.state is State.PAUSED
    assert handle_line(engine, "/cancel T1").ok
    assert engine.heads_down_until("a") is None
    assert engine.state is State.RUNNING
    again = restored(stored, clock)
    assert durable(again, ("a", "b", "c")) == durable(engine, ("a", "b", "c"))


def test_cancel_refuses_finished_unknown_and_late_requests() -> None:
    engine, _stored, _clock, (a, b, c) = _started()
    engine.post(a, "work", tasks=[{"title": "w", "owns": ["w.py"], "claim": True}])
    engine.post(b, "", kind="pass")
    assert handle_line(engine, "/create-task to drop").ok
    assert handle_line(engine, "/cancel T2").ok
    engine.take_new(c)
    engine.post(c, "", kind="pass")
    engine.post(a, "merged", task_updates=[{"id": "T1", "status": "merged"}])
    assert not handle_line(engine, "/cancel T1").ok
    assert not handle_line(engine, "/cancel T2").ok
    assert not handle_line(engine, "/cancel T99").ok
    assert not handle_line(engine, "/cancel nonsense").ok
    usage = handle_line(engine, "/cancel")
    assert not usage.ok and "Usage" in usage.text
    assert handle_line(engine, "/create-task late one").ok
    engine.end()
    assert not handle_line(engine, "/cancel T3").ok
    assert _task(engine, "T3")["status"] == "open"


def test_commands_list_advertises_create_and_cancel() -> None:
    names = [c.name for c in COMMANDS]
    assert "/create-task" in names and "/cancel" in names


# ----- Web drawer -----------------------------------------------------------------------------

# A stand-in for the browser document: elements keep children, dataset, value, listeners and
# focus, which is all `tasks.js` and `dom.js` use.
_FAKE_DOM = r"""
class FakeEl {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parent = null;
    this.dataset = {};
    this.className = "";
    this.ownText = "";
    this.listeners = {};
    this.disabled = false;
    this.value = "";
    this.checked = false;
    this.classList = {
      _s: new Set(),
      add(...xs) { xs.forEach((x) => this._s.add(x)); },
      remove(...xs) { xs.forEach((x) => this._s.delete(x)); },
      contains(x) { return this._s.has(x); },
      toggle(x, on) { if (on === undefined) { if (this._s.has(x)) this._s.delete(x); else this._s.add(x); } else if (on) this._s.add(x); else this._s.delete(x); },
    };
  }
  set textContent(v) { this.ownText = String(v); this.children = []; }
  get textContent() { return this.ownText + this.children.map((c) => c.textContent).join(""); }
  appendChild(c) { c.parent = this; this.children.push(c); return c; }
  replaceChildren(...cs) { this.children = []; cs.forEach((c) => this.appendChild(c)); }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  async fire(type, ev = {}) { for (const fn of this.listeners[type] || []) await fn(ev); }
  contains(n) { for (let x = n; x; x = x.parent) if (x === this) return true; return false; }
  get options() { return this.children.filter((c) => c.tagName === "OPTION"); }
  focus() { globalThis.document.activeElement = this; }
  blur() { if (globalThis.document.activeElement === this) globalThis.document.activeElement = null; }
  all() { return [this, ...this.children.flatMap((c) => c.all())]; }
  find(key) { return this.all().find((n) => key in n.dataset); }
}
globalThis.document = { activeElement: null, createElement: (t) => new FakeEl(t) };
const mk = () => new FakeEl("div");
const els = {
  tasksActiveList: mk(), tasksFinishedSection: mk(), tasksFinishedList: mk(),
  tasksBadge: mk(), tasksActiveCount: mk(), tasksShowFinished: mk(),
  tasksCreateInput: mk(), tasksCreateCount: mk(), tasksCreateBtn: mk(),
};
const tick = () => new Promise((r) => setTimeout(r, 5));
"""


def _run_drawer(body: str) -> object:
    """Runs a scenario against `createTasksDrawer` under Node and returns what it prints.

    Args:
        body: JavaScript run after the fake document, `els` and the `tasks` module exist;
            it must assign the value to report to `out`.
    """
    script = (
        'import { pathToFileURL } from "node:url";'
        + _FAKE_DOM
        + f"const tasks = await import(pathToFileURL({json.dumps(str(_TASKS_JS))}).href);"
        + "let out = null;"
        + body
        + "process.stdout.write(JSON.stringify(out));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


# Three unfinished tasks and a roster in which c is leaving, so it is never offered.
_STATUS = {
    "tasks": [
        {"id": "T1", "status": "open", "title": "open one", "seq": 3, "by": "jim"},
        {
            "id": "T2",
            "status": "claimed",
            "title": "claimed",
            "seq": 4,
            "claimed_by": "a",
        },
        {
            "id": "T3",
            "status": "pushed",
            "title": "pushed",
            "seq": 5,
            "claimed_by": "b",
        },
    ],
    "roster": [{"name": "a"}, {"name": "b"}, {"name": "c", "leaving": True}],
}

_SETUP = f"""
const sent = [];
let accept = true;
let confirmAnswer = false;
const drawer = tasks.createTasksDrawer({{
  els,
  isExpanded: () => false,
  sendLine: async (line) => {{ sent.push(line); return accept; }},
  confirm: () => confirmAnswer,
}});
drawer.bindEvents();
const status = {json.dumps(_STATUS)};
drawer.syncFromStatus(status);
const card = (id) => els.tasksActiveList.children.find((li) => li.dataset.taskId === id);
const control = (id, key) => card(id).find(key);
"""


def test_unfinished_cards_get_controls_and_finished_cards_do_not() -> None:
    out = _run_drawer(
        _SETUP
        + """
globalThis.fetch = async () => ({ ok: true, json: async () => ({ tasks: [
  { id: "T4", status: "merged", title: "m", seq: 6 },
  { id: "T5", status: "cancelled", title: "x", seq: 7 },
] }) });
els.tasksShowFinished.checked = true;
await els.tasksShowFinished.fire("change");
await tick();
out = {
  active: els.tasksActiveList.children.map((li) => ({
    id: li.dataset.taskId,
    cancel: Boolean(li.find("taskCancel")),
    seats: li.find("taskAssign").options.map((o) => o.value),
  })),
  finished: els.tasksFinishedList.children.map((li) => ({
    id: li.dataset.taskId,
    controls: Boolean(li.find("taskCancel") || li.find("taskAssign")),
  })),
};
"""
    )
    assert out["active"] == [
        {"id": "T3", "cancel": True, "seats": ["", "a"]},
        {"id": "T2", "cancel": True, "seats": ["", "b"]},
        {"id": "T1", "cancel": True, "seats": ["", "a", "b"]},
    ]
    assert out["finished"] == [
        {"id": "T5", "controls": False},
        {"id": "T4", "controls": False},
    ]


def test_reassign_and_cancel_send_their_commands() -> None:
    out = _run_drawer(
        _SETUP
        + """
const menu = control("T2", "taskAssign");
menu.value = "b";
await menu.fire("change");
await control("T1", "taskCancel").fire("click");
const beforeConfirm = [...sent];
confirmAnswer = true;
await control("T1", "taskCancel").fire("click");
out = { beforeConfirm, sent };
"""
    )
    assert out["beforeConfirm"] == ["/assign T2 b"]
    assert out["sent"] == ["/assign T2 b", "/cancel T1"]


def test_a_menu_in_use_is_not_rebuilt_until_focus_leaves() -> None:
    out = _run_drawer(
        _SETUP
        + """
const held = card("T2");
control("T2", "taskAssign").focus();
drawer.syncFromStatus({ ...status, tasks: status.tasks.slice(1) });
const keptWhileFocused = card("T2") === held && Boolean(card("T1"));
control("T2", "taskAssign").blur();
await els.tasksActiveList.fire("focusout");
await tick();
out = { keptWhileFocused, rebuilt: card("T2") !== held, dropped: !card("T1") };
"""
    )
    assert out == {"keptWhileFocused": True, "rebuilt": True, "dropped": True}


def test_create_box_sends_a_collapsed_title_and_clears_only_when_accepted() -> None:
    out = _run_drawer(
        _SETUP
        + """
els.tasksCreateInput.value = "   ";
await els.tasksCreateBtn.fire("click");
const blankSent = sent.length;
els.tasksCreateInput.value = "  Fix\\n  the   bug ";
accept = false;
await els.tasksCreateBtn.fire("click");
const keptOnRefusal = els.tasksCreateInput.value;
accept = true;
await els.tasksCreateInput.fire("keydown", { key: "Enter", ctrlKey: true, preventDefault() {} });
await tick();
out = { blankSent, keptOnRefusal, sent, after: els.tasksCreateInput.value };
"""
    )
    assert out["blankSent"] == 0
    assert out["keptOnRefusal"] == "  Fix\n  the   bug "
    assert out["sent"] == ["/create-task Fix the bug", "/create-task Fix the bug"]
    assert out["after"] == ""


def test_task_title_cap_is_500_chars_and_create_counter_updates() -> None:
    assert MAX_TITLE_CHARS == 500
    out = _run_drawer(
        _SETUP
        + """
const initial = { count: els.tasksCreateCount.textContent, disabled: els.tasksCreateBtn.disabled };
els.tasksCreateInput.value = "  hello\\n   world  ";
await els.tasksCreateInput.fire("input");
const collapsed = { count: els.tasksCreateCount.textContent, disabled: els.tasksCreateBtn.disabled };

els.tasksCreateInput.value = "a".repeat(460);
await els.tasksCreateInput.fire("input");
const warning = {
  count: els.tasksCreateCount.textContent,
  amber: els.tasksCreateCount.classList.contains("text-amber-300"),
  disabled: els.tasksCreateBtn.disabled,
};

els.tasksCreateInput.value = "x".repeat(501);
await els.tasksCreateInput.fire("input");
await els.tasksCreateBtn.fire("click");
const overLimit = {
  count: els.tasksCreateCount.textContent,
  rose: els.tasksCreateCount.classList.contains("text-rose-400"),
  disabled: els.tasksCreateBtn.disabled,
  sentCount: sent.length,
};

els.tasksCreateInput.value = "y".repeat(500);
await els.tasksCreateInput.fire("input");
await els.tasksCreateBtn.fire("click");
await tick();
const valid500 = {
  count: els.tasksCreateCount.textContent,
  sentCount: sent.length,
  cleared: els.tasksCreateInput.value === "",
  disabledAfterClear: els.tasksCreateBtn.disabled,
};
out = { initial, collapsed, warning, overLimit, valid500 };
"""
    )
    assert out["initial"] == {"count": "0/500", "disabled": True}
    assert out["collapsed"] == {"count": "11/500", "disabled": False}
    assert out["warning"] == {"count": "460/500", "amber": True, "disabled": False}
    assert out["overLimit"] == {
        "count": "501/500",
        "rose": True,
        "disabled": True,
        "sentCount": 0,
    }
    assert out["valid500"] == {
        "count": "0/500",
        "sentCount": 1,
        "cleared": True,
        "disabledAfterClear": True,
    }
