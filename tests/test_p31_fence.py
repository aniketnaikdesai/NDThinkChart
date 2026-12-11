"""P31-T4 — the phase fence for D105–D109 (``AC-D109.3``, the P31 pins,
DG140's structural guard, the scope record, and the phase's own decisions).

One assertion per named artefact a later phase could quietly move. Every
value is read off the live modules or the live requirements record — nothing
is copied from prose, and no literal file/line count or phase commit hash is
pinned, so a later phase can extend the record without reddening this fence.

The fence pins:

* the requirements record's own markers: the existing-repository sentence,
  the ``D1``–``D104`` record (presence per id in *a* heading, with the
  intentionally unnumbered ``D29``–``D35`` excluded), ``D105``–``D109``,
  ``AC-D1.1``–``AC-D104.3`` plus ``AC-D105.1``–``AC-D109.3``, ``A1``–``A257``,
  ``R1``–``R199``, a standalone ``Status:`` marker in every pre-existing phase
  section (``P15``–``P30``), and the ``Current Tech Stack`` section naming one
  active chart engine;
* the P31 pins read off the live modules (not prose): ``RT_BAR_SECONDS``,
  ``COALESCE_MS``/``LIVE_OPS``, ``ENVELOPE_VERSION``/``CHANNELS``,
  ``S0_TICKS``'s registry membership and replay inclusion, the three frozen
  signatures, ``_LAST_TRADE_TICK_TYPE``, ``MD_LINE_CAP`` and ``push_tick``'s
  2-tuple shape;
* DG140's structural guard, shaped with ``ast`` so each failure names its own
  module: op construction only in ``ui/lwc_view.py``/``ui/lwc_bridge.py``, no
  page reference or op literal in ``ui/ticker_session.py``, that module's
  ``QTimer`` attribute-name set and its freedom from ``COALESCE_MS``, and the
  three/one ``tick_price``/``tick_size`` consumer sites;
* the phase's own decisions on the live tree: the retained ``_closing`` bucket
  (a rollover keeps it; only ``adopt_period_base``/``drop_period_base`` and the
  ordered-stream merge clear it), ``push_tick``'s refusal of an older bucket,
  ``_append_bar``'s ``ts``-keyed upsert with the floor-aware cap,
  ``_replace_row``'s republish through the unchanged ``set_series`` (never an
  older-row ``update_bar``), the bridge's one-log rule
  (``_log_append``/``_drop_series_entries``/``_slot_matches``), the tick-line
  lease predicate, and ``release_resources`` clearing the live index;
* the scope record — the union of ``git diff --name-only <meta.baseline_commit>``
  and the untracked files against the P31 allowlist, with any shipped
  ``chart_assets/lwc/`` change a red. This one case is **phase-scoped**: it
  runs while the task graph's ``meta.phase`` is ``P31`` and, once the phase's
  review log's last non-empty line is ``Status: REVIEW_COMPLETE``, skips with
  a reason (Q-98), because a fixed-baseline diff pinned inside pytest forever
  would redden every later phase (the P29/P30 fence precedent). After the
  close the delta is a fixed record and later authorised deltas are governed
  by their own quick-task specs. ``test_every_graph_declared_tests_path_is_in_
  the_allowlist`` is **phase-scoped too** (``meta.phase == "P31"``): the live
  case skips with a reason on any other phase, while its decision function
  ``_graph_declared_tests_breaches`` still executes against synthetic
  P31-shaped graphs in ``tmp_path`` — so an under-declared graph is still
  caught. It is the machine-checkable half of the delta record; the full
  listing is also written to the task result;
* ``docs/codebase-map.md``'s P31 note, read-only (the map is Plan-owned — this
  suite never writes a map line).

Known node-gate gap (P31, recorded here rather than asserted green):
``chart_assets/lwc/all.js`` requires only four suites — ``chart.test.js``,
``envelope.test.js``, ``volume_scale.test.js``, ``gestures.test.js`` — while
five more suites are on disk: ``controls.test.js``, ``follow_offset.test.js``,
``historical_row.test.js``, ``interaction.controls.test.js`` and
``tz_format.test.js``. So ``node --test chart_assets/lwc/`` does not run them.
The P31-03 node suite (``historical_row.test.js``) is therefore validated by
its own-file invocation, ``node --test
chart_assets/lwc/historical_row.test.js``, not by the directory gate.
``all.js`` is outside this task's footprint, and any change to a shipped
``chart_assets/lwc/`` file is a P31 scope red, so the gap is recorded here for
the phase review rather than fixed in this wave.

G7 is **owner-run and never claimed here**: no case in this suite asserts that
live TWS accepts both a tick line and an RT-bar line for one contract, that the
candle visibly moves in a real window, or that a forced reconnect resumes both
lines live.
"""

from __future__ import annotations

import ast
import inspect
import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from test_d64_batch_gate import phase_is_closed

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = REPO_ROOT / "docs" / "requirements" / "requirements.md"
CODEBASE_MAP = REPO_ROOT / "docs" / "codebase-map.md"
TASK_GRAPH = REPO_ROOT / "docs" / "tasks" / "task-graph.json"

#: The Existing Repository marker sentence (R25's standing rule).
MARKER_SENTENCE = "This is an existing repository."

#: ``D29``–``D35`` are intentionally unassigned (the batch numbering jumps
#: ``D28`` → ``D36``); the record says so, and no heading can carry them.
UNNUMBERED_DEFECTS = frozenset(range(29, 36))

#: Defects whose record carries no ``AC-D<n>.<m>`` ledger (requirement
#: resolutions, not feature defects).
DEFECTS_WITHOUT_CRITERIA = UNNUMBERED_DEFECTS | {42, 43}

#: P31's own criteria: the ``AC-D105.1``–``AC-D109.3`` ledger, per defect.
P31_CRITERIA = {
    105: (1, 2, 3),
    106: (1, 2, 3, 4),
    107: (1, 2, 3),
    108: (1, 2),
    109: (1, 2, 3),
}

#: The phase sections whose standalone ``Status:`` marker the record keeps.
PRE_P31_PHASES = range(15, 31)

#: The five suites P31 adds (four pytest files, one node file).
NEW_SUITES = (
    "tests/test_d105_d106_tick_candle.py",
    "tests/test_d107_d109_tick_line.py",
    "tests/test_p31_page_path.py",
    "tests/test_p31_fence.py",
    "chart_assets/lwc/historical_row.test.js",
)

#: The six production modules P31 edits (the map's P31 note names them).
MOVED_ROWS = (
    "ibkr/realtime_bars.py",
    "data/bar_aggregator.py",
    "ui/ticker_session.py",
    "ui/main_window.py",
    "ui/lwc_bridge.py",
    "ui/lwc_view.py",
)

#: The five non-bar channels (unchanged by P31).
CHANNELS = ("studies", "interaction", "alarms", "drawings", "overlays")

#: The P31 allowlist: six production files, four new pytest modules, the one
#: new node suite, the two declared existing-suite edits, the five
#: re-baselined legacy suites the graph now declares (ESC-152), and ``docs/``.
#: ``docs/`` is matched by prefix, not enumerated.
#: ``test_every_graph_declared_tests_path_is_in_the_allowlist`` keeps this set
#: in step with the task graph so an under-declared phase reddens here.
P31_ALLOWLIST = frozenset(
    {
        "ibkr/realtime_bars.py",
        "data/bar_aggregator.py",
        "ui/ticker_session.py",
        "ui/main_window.py",
        "ui/lwc_bridge.py",
        "ui/lwc_view.py",
        "tests/test_d105_d106_tick_candle.py",
        "tests/test_d107_d109_tick_line.py",
        "tests/test_p31_page_path.py",
        "tests/test_p31_fence.py",
        "chart_assets/lwc/historical_row.test.js",
        "tests/test_d69_d70_bridge_contract.py",
        "tests/test_p11_symbol_memory.py",
        # ESC-152: the five re-baselined legacy suites declared in the P31
        # graph's tests/ footprint (the delta was under-declared without them).
        "tests/test_d27_reconnect.py",
        "tests/test_d41_removal.py",
        "tests/test_d45_removal.py",
        "tests/test_d64_batch_gate.py",
        "tests/test_p19_prefetch_depth.py",
    }
)

#: Shipped page assets: a change to any of these is a P31 scope red.
SHIPPED_PAGE_ASSETS = frozenset(
    {
        "chart_assets/lwc/chart.js",
        "chart_assets/lwc/envelope.js",
        "chart_assets/lwc/primitives.js",
        "chart_assets/lwc/lightweight-charts.standalone.production.js",
    }
)

#: The node directory gate's actual require list (from ``all.js``), and the
#: suites on disk it does not load. Recorded, not asserted green — see the
#: module docstring.
NODE_GATE_GAP_SUITES = (
    "controls.test.js",
    "follow_offset.test.js",
    "historical_row.test.js",
    "interaction.controls.test.js",
    "tz_format.test.js",
)
NODE_STANDALONE_INVOCATION = "node --test chart_assets/lwc/historical_row.test.js"

#: The tick-price consumer sites DG140 pins (the third is the session relay).
TICK_PRICE_CONSUMERS = frozenset(
    {"on_tick_price", "_on_session_tick_price", "_on_option_tick_price"}
)
TICK_SIZE_CONSUMERS = frozenset({"on_tick_size"})

#: The session's pre-P31 ``QTimer`` attribute names — no tick timer may join.
TICKER_SESSION_TIMERS = frozenset(
    {
        "_history_wave_timer",
        "_silence_timer",
        "_wave_continue_timer",
        "_prime_timer",
    }
)


# ── helpers ────────────────────────────────────────────────────────────────

def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _headings(text: str) -> list[str]:
    """Every markdown heading line, at any level (1–6 ``#``)."""
    return [line for line in text.splitlines() if re.match(r"^#{1,6} \S", line)]


def _section(text: str, start_marker: str, end_pattern: str) -> str:
    """The slice from ``start_marker`` to the next ``end_pattern`` match."""
    start = text.index(start_marker)
    rest = text[start + len(start_marker):]
    match = re.search(end_pattern, rest, re.M)
    return rest[: match.start()] if match else rest


def _parse(path: Path) -> ast.Module:
    return ast.parse(_text(path))


def _method_node(tree: ast.Module, name: str):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"method {name!r} not found")


def _is_op_construction(node: ast.AST) -> bool:
    """True for a dict literal constructing ``{"op": "update_bar", ...}``."""
    if not isinstance(node, ast.Dict):
        return False
    keys = [
        key.value if isinstance(key, ast.Constant) else None for key in node.keys
    ]
    if "op" not in keys or "series" not in keys:
        return False
    op_value = node.values[keys.index("op")]
    return isinstance(op_value, ast.Constant) and op_value.value == "update_bar"


def _attr_assign_methods(
    tree: ast.Module, attr: str, *, none_only: bool
) -> set[str]:
    """Methods assigning ``self.<attr> = ...`` (optionally ``= None`` only)."""
    found: set[str] = set()
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(func):
            if not isinstance(node, ast.Assign):
                continue
            targets_attr = any(
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
                and target.attr == attr
                for target in node.targets
            )
            if not targets_attr:
                continue
            is_none = isinstance(node.value, ast.Constant) and node.value.value is None
            if none_only and not is_none:
                continue
            if not none_only and is_none:
                continue
            found.add(func.name)
    return found


def _dotted(node: ast.AST) -> str:
    """A dotted spelling of an attribute/name chain (best effort)."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _connect_targets(tree: ast.Module, signal: str) -> set[str]:
    """The last name of every ``b.<signal>.connect(<target>)`` target."""
    targets: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "connect"):
            continue
        receiver = func.value
        if not (isinstance(receiver, ast.Attribute) and receiver.attr == signal):
            continue
        base = receiver.value
        if not (isinstance(base, ast.Name) and base.id == "b"):
            continue
        if node.args:
            targets.add(_dotted(node.args[0]).rsplit(".", 1)[-1])
    return targets


def _replay_include_names(tree: ast.Module) -> set[str]:
    """The names in ``self.sub_manager.replay_all(include_types={...})``."""
    for node in ast.walk(_method_node(tree, "_replay_subscriptions")):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "replay_all"):
            continue
        for keyword in node.keywords:
            if keyword.arg != "include_types":
                continue
            if isinstance(keyword.value, ast.Set):
                return {
                    element.id
                    for element in keyword.value.elts
                    if isinstance(element, ast.Name)
                }
    raise AssertionError("_replay_subscriptions has no include_types={...} set")


# ── AC-D109.3 / P31-T4-01 — the requirements record's markers ───────────────

def test_existing_repository_marker_and_current_tech_stack_are_present():
    text = _text(REQUIREMENTS)
    assert MARKER_SENTENCE in text

    # The stack section itself, not merely a mention of its name.
    assert re.search(r"(?m)^\*\*Current Tech Stack:\*\*", text)
    stack = _section(text, "**Current Tech Stack:**", r"(?m)^## ")
    assert "Lightweight Charts" in stack
    # Exactly one active engine: the shipped end state names LWC and says the
    # prior engine is gone, with no selector and no second engine.
    assert "no second engine" in stack
    assert "pyqtgraph is NOT part of the stack" in stack
    assert "not installed, imported, selected or retained" in stack


def test_d1_to_d104_are_present_per_id_in_a_heading():
    headings = _headings(_text(REQUIREMENTS))
    missing = [
        defect
        for defect in range(1, 105)
        if defect not in UNNUMBERED_DEFECTS
        and not any(
            re.search(rf"\bD{defect}\b", heading) for heading in headings
        )
    ]
    assert not missing, f"D1–D104 ids missing from every heading: {missing}"

    # P31's own entries are the ``#### D105``–``#### D109`` sub-headings.
    for defect in range(105, 110):
        assert any(
            re.match(rf"^#### D{defect}\b", heading) for heading in headings
        ), f"#### D{defect} entry missing"


def test_acceptance_criteria_ranges_are_present():
    text = _text(REQUIREMENTS)

    # The standing range's endpoint definitions.
    assert re.search(r"\*\*AC-D1\.1\b", text)
    assert re.search(r"\*\*AC-D104\.3\b", text)

    # Presence per defect family across the whole ledger, minus the defects
    # the record itself states carry no numbered criteria.
    missing = [
        defect
        for defect in range(1, 101)
        if defect not in DEFECTS_WITHOUT_CRITERIA
        and not re.search(rf"\*\*AC-D{defect}\.\d", text)
    ]
    assert not missing, f"AC-D<defect>.<n> families missing: {missing}"

    # P31's own AC-D105.1–AC-D109.3, criterion by criterion.
    assert re.search(r"\*\*AC-D109\.3\b", text)
    for defect, suffixes in P31_CRITERIA.items():
        for suffix in suffixes:
            assert re.search(rf"\*\*AC-D{defect}\.{suffix}\b", text), (
                f"AC-D{defect}.{suffix} missing"
            )


def test_assumption_and_risk_ranges_are_present():
    text = _text(REQUIREMENTS)

    def missing_assumptions(numbers) -> list[int]:
        return [
            n
            for n in numbers
            if not re.search(
                rf"(?m)^(?:\| A{n}(?=[ |—])|- \*\*A{n} —)", text
            )
        ]

    def missing_risks(numbers) -> list[int]:
        return [
            n
            for n in numbers
            if not re.search(
                rf"(?m)^(?:\| R{n}(?=[ |—])|- \*\*R{n} —)", text
            )
        ]

    assert not missing_assumptions(range(1, 258)), (
        f"A1–A257 ids missing: {missing_assumptions(range(1, 258))}"
    )
    assert not missing_risks(range(1, 200)), (
        f"R1–R199 ids missing: {missing_risks(range(1, 200))}"
    )


def test_every_pre_existing_phase_status_marker_is_present():
    text = _text(REQUIREMENTS)
    lines = text.splitlines()

    phase_starts = [
        (index, int(match.group(1)))
        for index, line in enumerate(lines, 1)
        for match in [re.match(r"^## Phase P(\d+) ", line)]
        if match
    ]
    by_phase = {number: index for index, number in phase_starts}
    for phase in PRE_P31_PHASES:
        assert phase in by_phase, f"## Phase P{phase} heading missing"

    # Each pre-existing phase section still carries its own standalone
    # ``Status:`` marker (the record's machine-readable handoff).
    for position, (start, number) in enumerate(phase_starts):
        if number >= 31:
            continue
        end = (
            phase_starts[position + 1][0]
            if position + 1 < len(phase_starts)
            else len(lines) + 1
        )
        section = "\n".join(lines[start - 1: end - 1])
        assert re.search(r"(?m)^Status:", section), (
            f"## Phase P{number} lost its standalone Status: marker"
        )

    # P31's own marker is present too (the phase record closes the same way).
    assert 31 in by_phase, "## Phase P31 heading missing"
    p31 = "\n".join(lines[by_phase[31] - 1:])
    assert re.search(r"(?m)^Status:", p31), "P31 lost its Status: marker"


# ── the P31 pins, read off the live modules ────────────────────────────────

def test_the_frozen_constants_are_unchanged():
    from ibkr import realtime_bars
    from services import md_line_guard
    from ui import lwc_bridge

    assert realtime_bars.RT_BAR_SECONDS == 5
    assert lwc_bridge.COALESCE_MS == 33
    assert lwc_bridge.LIVE_OPS == frozenset({"update_bar"})
    assert lwc_bridge.ENVELOPE_VERSION == 1
    assert lwc_bridge.CHANNELS == CHANNELS
    assert lwc_bridge.KNOWN_SERIES == frozenset({"candles", "volume"})
    assert md_line_guard.MD_LINE_CAP == 100


def test_s0_ticks_is_a_registry_type_and_is_replayed():
    from ibkr.subscription_manager import (
        MARKET_DATA,
        OPTION_LEGS,
        RT_BARS,
        S0_TICKS,
    )

    assert S0_TICKS == "s0_ticks"
    assert S0_TICKS in {RT_BARS, MARKET_DATA, S0_TICKS, OPTION_LEGS}

    tree = _parse(REPO_ROOT / "ui" / "main_window.py")
    include = _replay_include_names(tree)
    assert include == {"RT_BARS", "S0_TICKS", "OPTION_LEGS"}, (
        f"_replay_subscriptions include set moved: {include}"
    )


def test_the_bridge_tick_signals_keep_their_wire_shapes():
    from ibkr.bridge import IBBridge

    bridge = IBBridge()
    signatures = {
        bytes(method.methodSignature()).decode()
        for index in range(bridge.metaObject().methodCount())
        for method in [bridge.metaObject().method(index)]
    }
    assert "tick_price(int,int,double)" in signatures
    assert "tick_size(int,int,int)" in signatures


def test_the_frozen_signatures_are_unchanged():
    from data.bar_aggregator import BarAggregator
    from ibkr.subscription_manager import SubscriptionManager
    from ui.lwc_view import LwcChartView
    from ui.main_window import MainWindow
    from ui.ticker_session import TickerSession

    assert list(inspect.signature(BarAggregator.push).parameters) == [
        "self", "ts", "o", "h", "l", "c", "vol",
    ]

    push_tick = inspect.signature(BarAggregator.push_tick)
    assert list(push_tick.parameters) == ["self", "trade_ts", "price"]

    assert list(inspect.signature(LwcChartView.update_live_bar).parameters) == [
        "self", "bar",
    ]

    on_tick = inspect.signature(TickerSession.on_tick_price)
    assert list(on_tick.parameters) == ["self", "req_id", "price", "trade_ts"]
    assert on_tick.parameters["trade_ts"].default is None

    assert list(inspect.signature(MainWindow._guard_md_lines).parameters) == [
        "self", "symbol", "purpose",
    ]

    replay_sig = inspect.signature(SubscriptionManager.replay_all)
    assert list(replay_sig.parameters) == ["self", "include_types"]
    assert replay_sig.parameters["include_types"].default is None

    assert list(inspect.signature(TickerSession._sync_tick_line).parameters) == [
        "self",
    ]
    assert list(inspect.signature(LwcChartView.set_series).parameters) == [
        "self", "mode", "rows",
    ]


def test_last_trade_tick_type_is_four_and_push_tick_returns_a_pair():
    from data.bar_aggregator import BarAggregator
    from ui.main_window import _LAST_TRADE_TICK_TYPE

    assert _LAST_TRADE_TICK_TYPE == 4

    agg = BarAggregator("FENCE", "1 min")
    stale = agg.push_tick(0, -1.0)  # a non-positive price is refused
    assert isinstance(stale, tuple) and len(stale) == 2
    assert stale == (None, False)

    opened = agg.push_tick(120, 100.0)
    assert isinstance(opened, tuple) and len(opened) == 2
    assert opened[0] is not None and opened[1] is True


# ── DG140's structural guard (ast) ─────────────────────────────────────────

def test_op_construction_is_confined_to_the_view_and_the_bridge():
    found = {
        str(path.relative_to(REPO_ROOT))
        for root in ("ui", "services", "data", "ibkr")
        for path in (REPO_ROOT / root).rglob("*.py")
        if any(_is_op_construction(node) for node in ast.walk(_parse(path)))
    }
    assert found == {"ui/lwc_view.py", "ui/lwc_bridge.py"}, (
        f"op-construction sites moved: {sorted(found)}"
    )


def test_the_session_never_talks_to_the_page():
    path = REPO_ROOT / "ui" / "ticker_session.py"
    tree = _parse(path)

    attributes = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
    }
    assert "send_ops" not in attributes
    assert "send_channel" not in attributes
    assert not any(_is_op_construction(node) for node in ast.walk(tree))


def test_the_session_timer_names_and_coalesce_reference_are_pinned():
    source = _text(REPO_ROOT / "ui" / "ticker_session.py")
    tree = _parse(REPO_ROOT / "ui" / "ticker_session.py")

    timers: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        value = node.value
        if not (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "QTimer"
        ):
            continue
        for target in node.targets:
            if isinstance(target, ast.Attribute):
                timers.add(target.attr)
    assert timers == TICKER_SESSION_TIMERS, (
        f"session QTimer attribute names moved: {sorted(timers)}"
    )
    assert "COALESCE_MS" not in source


def test_the_tick_price_consumer_sites_are_three_and_tick_size_one():
    tree = _parse(REPO_ROOT / "ui" / "main_window.py")
    assert _connect_targets(tree, "tick_price") == TICK_PRICE_CONSUMERS
    assert _connect_targets(tree, "tick_size") == TICK_SIZE_CONSUMERS


# ── the phase's own decisions, read off the live tree ──────────────────────

def test_the_closing_bucket_is_retained_and_only_adopt_drop_or_merge_clear_it():
    from data.bar_aggregator import BarAggregator

    tree = _parse(REPO_ROOT / "data" / "bar_aggregator.py")

    # A rollover keeps the closed state; only adopt/drop and the ordered-stream
    # merge (a bar for the open bucket) clear the slot. Nulling on a rollover
    # would drop the just-closed bucket's late bar (RC-1/RC-12).
    assert {"push", "push_tick"} <= _attr_assign_methods(
        tree, "_closing", none_only=False
    )
    none_methods = _attr_assign_methods(tree, "_closing", none_only=True)
    assert {"adopt_period_base", "drop_period_base"} <= none_methods
    assert "push" in none_methods  # the merge branch: an ordered stream

    push_source = inspect.getsource(BarAggregator.push)
    rollover_start = push_source.index("elif ps > self._state.period_start:")
    rollover_end = push_source.index("else:", rollover_start)
    rollover = push_source[rollover_start:rollover_end]
    assert "self._closing = self._state" in rollover
    assert "self._closing = None" not in rollover

    tick_source = inspect.getsource(BarAggregator.push_tick)
    assert "self._closing = self._state" in tick_source

    # Behaviour: a tick opens a new bucket, the just-closed bucket is retained,
    # and the late bar completes *that* row instead of being dropped.
    t0 = (1_700_000_000 // 60) * 60
    emitted: list[tuple] = []
    agg = BarAggregator(
        "FENCE", "1 min", on_bar_update=lambda bar, is_new: emitted.append(
            (bar, is_new)
        )
    )
    agg.push(t0, 10.0, 10.0, 10.0, 10.0, 1.0)
    agg.push(t0 + 50, 10.5, 11.0, 9.5, 10.2, 2.0)
    assert agg._closing is None

    opened, is_new = agg.push_tick(t0 + 60, 12.0)
    assert is_new is True and opened.ts == t0 + 60
    assert agg._closing is not None and agg._closing.period_start == t0
    assert agg._state.period_start == t0 + 60

    emitted.clear()
    agg.push(t0 + 55, 10.8, 11.5, 9.4, 11.0, 3.0)
    assert len(emitted) == 1
    row, row_is_new = emitted[0]
    assert row.ts == t0
    assert row_is_new is False
    assert row.volume == 6.0  # 1 + 2 + 3, added exactly once
    assert row.high == 11.5 and row.close == 11.0
    assert agg._state.volume == 0.0  # the open bucket is untouched

    # A bar for the open bucket proves no older bar can arrive: it clears the
    # retained slot (the ordered-stream rule, not a rollover).
    agg.push(t0 + 60, 12.0, 12.0, 12.0, 12.0, 1.0)
    assert agg._closing is None

    # adopt/drop also clear it (a rendered period row is not a stream).
    from data.models import Bar

    agg.adopt_period_base(
        Bar("FENCE", "1 min", t0 + 120, 1, 1, 1, 1, 1)
    )
    assert agg._closing is None
    agg.drop_period_base()
    assert agg._closing is None


def test_push_tick_refuses_an_older_bucket():
    from data.bar_aggregator import BarAggregator

    t0 = (1_700_000_000 // 60) * 60
    agg = BarAggregator("FENCE", "1 min")
    agg.push_tick(t0, 100.0)
    assert agg._state.period_start == t0

    # Clear the separate tick watermark so the older-bucket guard, not the
    # watermark, is the branch under test.
    agg._last_tick_ts = None
    before = agg.current_bar()
    assert agg.push_tick(t0 - 1, 99.0) == (None, False)
    after = agg.current_bar()
    assert before == after
    assert agg._state.period_start == t0


def test_append_bar_is_a_ts_keyed_upsert_with_the_floor_cap():
    from data.models import Bar
    from ui.ticker_session import TickerSession
    from ui import ticker_session as ticker_module

    def row(ts: int, close: float = 1.0) -> Bar:
        return Bar("FENCE", "1 min", ts, 1.0, 1.0, 1.0, close, 1.0)

    session = TickerSession.__new__(TickerSession)
    session._bars = {"1 min": [row(120, 1.0)]}
    session._wave_extended_hours = False

    # Same ts replaces in place, never appends a second observation.
    TickerSession._append_bar(session, "1 min", row(120, 2.0), False)
    assert len(session._bars["1 min"]) == 1
    assert session._bars["1 min"][0].close == 2.0

    # A newer ts appends.
    TickerSession._append_bar(session, "1 min", row(180, 3.0), True)
    assert [bar.ts for bar in session._bars["1 min"]] == [120, 180]

    # A ts the series does not hold is a silent no-op.
    TickerSession._append_bar(session, "1 min", row(150, 4.0), False)
    assert [bar.ts for bar in session._bars["1 min"]] == [120, 180]

    # The floor-aware cap stays in the method and trims the head.
    source = inspect.getsource(TickerSession._append_bar)
    assert "bisect.bisect_left" in source
    assert "floor_bar_budget(timeframe, self._wave_extended_hours)" in source
    assert "del series[: len(series) - cap]" in source

    original = ticker_module.floor_bar_budget
    ticker_module.floor_bar_budget = lambda timeframe, eth: 2
    try:
        TickerSession._append_bar(session, "1 min", row(240, 5.0), True)
        assert [bar.ts for bar in session._bars["1 min"]] == [180, 240]
    finally:
        ticker_module.floor_bar_budget = original


def test_replace_row_republishes_and_never_emits_an_older_update_bar(qapp):
    from data.models import Bar
    from ui.lwc_view import LwcChartView

    view = LwcChartView(tz_offset=0.0)
    view._symbol = "FENCE"
    view._timeframe = "5 mins"
    view._ext_hours = False
    view._bars = [
        Bar("FENCE", "5 mins", 120, 1.0, 1.0, 1.0, 1.0, 1.0),
        Bar("FENCE", "5 mins", 180, 2.0, 2.0, 2.0, 2.0, 2.0),
    ]

    source = inspect.getsource(LwcChartView._replace_row)
    assert "self.set_series(self._mode, list(self._bars))" in source
    assert "update_bar" not in source

    corrected = Bar("FENCE", "5 mins", 120, 1.0, 1.5, 0.5, 1.5, 3.0)
    view._replace_row(corrected)

    ops = view._bridge.replay_log()
    kinds = [op["op"] for op in ops]
    assert "set_bars" in kinds and "set_volume" in kinds
    assert "update_bar" not in kinds
    assert [bar.ts for bar in view._bars] == [120, 180]
    assert view._bars[0].close == 1.5

    # A row the series does not hold is a no-op (AR-P31-14).
    before = len(view._bridge.replay_log())
    view._replace_row(Bar("FENCE", "5 mins", 999, 1.0, 1.0, 1.0, 1.0, 1.0))
    assert len(view._bridge.replay_log()) == before


def test_the_bridge_log_keeps_one_live_entry_per_key_and_drops_a_replace(
    qapp,
):
    from data.models import Bar
    from ui.lwc_bridge import LwBridge, apply_ops_to_bars, candles_set_op, volume_set_op

    def update(ts: int, close: float) -> dict:
        return {
            "op": "update_bar",
            "series": "candles",
            "cols": {
                "ts": [ts],
                "open": [close],
                "high": [close],
                "low": [close],
                "close": [close],
            },
        }

    bridge = LwBridge()
    bridge.send_ops([update(100, 1.0)])
    assert len(bridge.replay_log()) == 1
    bridge.send_ops([update(100, 1.5)])
    assert len(bridge.replay_log()) == 1
    assert bridge.replay_log()[0]["cols"]["close"] == [1.5]

    # A replace drops that series' earlier entries; a post-replace update
    # appends instead of rewriting a pre-replace slot (RC-2/RC-13).
    rows = [
        Bar("FENCE", "1 min", 100, 9.0, 9.0, 9.0, 9.0, 9.0),
        Bar("FENCE", "1 min", 200, 9.0, 9.0, 9.0, 9.0, 9.0),
    ]
    bridge.send_ops([candles_set_op(rows), volume_set_op(rows)])
    assert [op["op"] for op in bridge.replay_log()] == ["set_bars", "set_volume"]

    bridge.send_ops([update(100, 2.0)])
    assert [op["op"] for op in bridge.replay_log()] == [
        "set_bars", "set_volume", "update_bar",
    ]
    folded = {row[0]: row[4] for row in apply_ops_to_bars(bridge.replay_log())}
    assert folded[100] == 2.0 and folded[200] == 9.0

    # The helpers that implement the rule are on the production class.
    assert callable(LwBridge._log_append)
    assert callable(LwBridge._drop_series_entries)
    assert callable(LwBridge._slot_matches)
    assert isinstance(bridge._live_log_index, dict)


def test_the_tick_line_lease_is_the_views_and_holders_predicate():
    from ui.ticker_session import TickerSession

    source = inspect.getsource(TickerSession._sync_tick_line)
    assert "wanted = bool(self._views) and self._rt_holders > 0" in source

    # Driven from the four lifecycle sites, never from a timer of its own.
    assert "_sync_tick_line()" in inspect.getsource(
        TickerSession.ensure_rt_subscribed
    )
    assert "_sync_tick_line()" in inspect.getsource(TickerSession.release_rt)
    assert "_sync_tick_line()" in inspect.getsource(TickerSession.detach_view)
    assert "_unsubscribe_tick()" in inspect.getsource(TickerSession.teardown)


def test_release_resources_clears_the_live_log_index(qapp):
    from ui.lwc_view import LwcChartView

    view = LwcChartView(tz_offset=0.0)
    bridge = view._bridge
    bridge._op_log.append(
        {
            "op": "update_bar",
            "series": "candles",
            "cols": {
                "ts": [120],
                "open": [1.0],
                "high": [1.0],
                "low": [1.0],
                "close": [1.0],
            },
        }
    )
    bridge._live_log_index["candles"] = {120: 0}

    view.release_resources()
    assert bridge._live_log_index == {}
    assert bridge._op_log == []

    # Idempotent.
    view.release_resources()
    assert bridge._live_log_index == {}


# ── the scope record and the map note ─────────────────────────────────────

def _in_allowlist(path: str) -> bool:
    return path in P31_ALLOWLIST or path.startswith("docs/")


def _graph_declared_tests_breaches(
    graph_path: Path, allowlist: frozenset[str] = P31_ALLOWLIST
) -> list[str]:
    """Sorted ``tests/`` paths a graph declares but ``allowlist`` does not allow.

    Pure over its arguments so synthetic P31-shaped graphs exercise the
    decision while the live case is phase-scoped (``AC-P31-GRAPHSCOPE``).
    """
    data = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    tasks = data.get("tasks") or ()
    if isinstance(tasks, dict):
        tasks = tasks.values()
    declared = {
        path
        for task in tasks
        if isinstance(task, dict)
        for path in task.get("touches_files") or ()
        if path.startswith("tests/")
    }
    return sorted(path for path in declared if path not in allowlist)


def _write_synthetic_p31_graph(
    path: Path, tests_paths: list[str]
) -> Path:
    """A minimal P31-shaped task graph declaring ``tests_paths``."""
    graph = {
        "meta": {"phase": "P31", "baseline_commit": "0" * 40},
        "tasks": [{"id": "P31-SYN-1", "touches_files": list(tests_paths)}],
    }
    path.write_text(json.dumps(graph), encoding="utf-8")
    return path


def test_every_graph_declared_tests_path_is_in_the_allowlist():
    """ESC-152: the allowlist is a superset of the graph's tests/ footprint.

    Phase-scoped to P31 (``AC-P31-GRAPHSCOPE``): on any later phase the live
    graph declares that phase's paths, which this fence cannot adjudicate, so
    the case skips with a reason naming the phase. The decision function
    remains a live assertion in the synthetic-graph cases below.

    The phase delta was under-declared once: five legacy suites were edited
    while absent from ``P31_ALLOWLIST``. Asserting the graph's own declaration
    against the allowlist means a phase that declares a file the fence does
    not allow reddens here, instead of tripping the footprint check later.
    """
    graph = json.loads(_text(TASK_GRAPH))
    phase = str((graph.get("meta") or {}).get("phase") or "")
    if phase != "P31":
        pytest.skip(
            "P31 graph-declared-tests guard is phase-scoped; task graph phase "
            f"is {phase!r}"
        )
    missing = _graph_declared_tests_breaches(TASK_GRAPH)
    assert not missing, (
        f"P31_ALLOWLIST is missing graph-declared tests/ paths: {missing}"
    )


def test_the_under_declaration_guard_still_executes(tmp_path):
    """The decision function executes even when the live case is phase-scoped.

    ``AC-P31-GRAPHSCOPE``: the live graph case skips outside P31, so this
    synthetic P31-shaped graph drives the same decision function and proves an
    under-declared phase is still caught.
    """
    graph = _write_synthetic_p31_graph(
        tmp_path / "graph.json",
        ["tests/test_not_p31_allowlisted.py"],
    )
    assert _graph_declared_tests_breaches(graph) == [
        "tests/test_not_p31_allowlisted.py"
    ]


def test_the_graph_declared_tests_guard_catches_under_declaration(tmp_path):
    """P32-T5-07: an allowlisted path plus an undeclared one names the latter."""
    graph = _write_synthetic_p31_graph(
        tmp_path / "graph.json",
        ["tests/test_p31_fence.py", "tests/test_not_p31_allowlisted.py"],
    )
    assert _graph_declared_tests_breaches(graph) == [
        "tests/test_not_p31_allowlisted.py"
    ]


def test_the_graph_declared_tests_guard_passes_an_all_allowlisted_graph(tmp_path):
    """P32-T5-07: an all-allowlisted synthetic graph names no breach."""
    graph = _write_synthetic_p31_graph(
        tmp_path / "graph.json", ["tests/test_p31_fence.py"]
    )
    assert _graph_declared_tests_breaches(graph) == []


def test_the_graph_guard_docstring_states_the_phase_scope():
    """P32-T5-06: the module no longer claims the graph guard is ungated."""
    flat = " ".join((__doc__ or "").split())
    assert "phase-scoped too" in flat
    assert "not gated" not in flat


def test_the_delta_scope_is_inside_the_p31_allowlist():
    """The phase's fixed-baseline diff, checked while the phase is open."""
    graph = json.loads(_text(TASK_GRAPH))
    meta = graph.get("meta", {})
    if meta.get("phase") != "P31":
        pytest.skip(
            f"phase-scoped delta record; task graph phase is {meta.get('phase')!r}"
        )
    if phase_is_closed(str(meta.get("phase"))):
        pytest.skip(
            "P31 phase is closed: docs/code_review/review_log_P31.md ends with "
            "'Status: REVIEW_COMPLETE'. The phase delta is a fixed record and "
            "later authorised deltas are governed by their own "
            "docs/build/quick/Q-*.md specs, not by this fixed-baseline fence; "
            "the under-declaration guard "
            "(test_every_graph_declared_tests_path_is_in_the_allowlist) still "
            "runs."
        )
    if shutil.which("git") is None:  # pragma: no cover - environment guard
        pytest.skip("git not available")

    baseline = meta["baseline_commit"]

    def run(*args: str) -> set[str]:
        completed = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, (
            f"git {' '.join(args)} failed: {completed.stderr.strip()}"
        )
        return {line for line in completed.stdout.splitlines() if line}

    changed = run("diff", "--name-only", baseline)
    untracked = run("ls-files", "--others", "--exclude-standard")
    scope = changed | untracked

    breaches = sorted(path for path in scope if not _in_allowlist(path))
    assert not breaches, f"P31 scope breach (outside the allowlist): {breaches}"

    shipped = sorted(scope & SHIPPED_PAGE_ASSETS)
    assert not shipped, f"P31 changed a shipped page asset: {shipped}"

    lwc_extra = sorted(
        path
        for path in scope
        if path.startswith("chart_assets/lwc/")
        and path != "chart_assets/lwc/historical_row.test.js"
    )
    assert not lwc_extra, (
        f"P31 changed a chart_assets/lwc/ file other than the new node suite: "
        f"{lwc_extra}"
    )

    required = set(MOVED_ROWS) | set(NEW_SUITES) | {
        "tests/test_d69_d70_bridge_contract.py",
        "tests/test_p11_symbol_memory.py",
    }
    missing = sorted(required - scope)
    assert not missing, f"P31 required paths absent from the delta: {missing}"


def test_the_five_new_suites_exist_on_disk():
    missing = [rel for rel in NEW_SUITES if not (REPO_ROOT / rel).is_file()]
    assert not missing, f"P31 suites missing from the tree: {missing}"


def test_the_map_carries_the_p31_note_read_only():
    text = _text(CODEBASE_MAP)
    note_start = text.index("P31 note (2026-12-02)")
    note_end = text.index("<!-- MAP-SKELETON:BEGIN -->")
    note = text[note_start:note_end]

    # The moved rows, the five suites, the no-new-module / no-shipped-page-
    # asset statement and G7's boundary are the plan-owned record this phase
    # must not lose. This suite never writes a map line.
    for rel in MOVED_ROWS:
        assert rel in note, f"P31 map note does not name the moved row {rel}"
    for rel in NEW_SUITES:
        name = rel.rsplit("/", 1)[-1]
        stem = name[:-3] if name.endswith(".py") else name
        assert name in note or stem in note, (
            f"P31 map note does not name the new suite {rel}"
        )

    # Prose claims may be line-wrapped in the note; compare the flattened text.
    flat = " ".join(note.split())
    assert "five suites" in flat
    assert "no production module" in flat
    assert "shipped page asset" in flat
    assert "G7 is owner-run and not claimed" in flat

    # A refresh appends, never replaces; the skeleton's root row stays
    # slash-free.
    for marker in ("P6 note", "P25 note", "P30 note"):
        assert marker in text, f"prior annotation lost: {marker}"
    assert "(root)/" not in text


def test_the_node_directory_gate_gap_is_recorded():
    """Option (b): record the gap instead of asserting ``all.js`` green.

    ``all.js`` is outside this task's footprint and a shipped-page-asset edit
    is a scope red, so the five suites the directory gate does not load are
    named here (and in the module docstring) with the standalone invocation
    that does run the new node suite. This makes the gap visible to the phase
    review; it does not silently pin ``all.js``'s four-suite list.
    """
    source = Path(__file__).read_text(encoding="utf-8")
    for name in NODE_GATE_GAP_SUITES:
        assert name in source, f"node-gate gap record lost {name}"
    assert NODE_STANDALONE_INVOCATION in source
    assert (REPO_ROOT / "chart_assets" / "lwc" / "historical_row.test.js").is_file()
