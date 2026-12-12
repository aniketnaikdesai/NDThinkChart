"""P32-T4 — the phase fence for D110 (the overnight session band).

One assertion per named artefact a later phase could quietly move. Every value
is read off the live modules or the live requirements record — nothing is
copied from prose, no literal file/line count or phase commit hash is pinned,
and the two fixed-baseline *delta* cases are phase-scoped (Q-98), so a later
phase can extend the record without reddening this fence.

The fence pins:

* the amended requirements record's own markers (``AC-D110.9``): the
  existing-repository sentence; the ``Current Tech Stack`` section; the D1
  amendment's four session rows (windows and the three colours with
  ``0.10``/``-10``); ``AC-D1.1``/``AC-D1.2``/``AC-D1.5``;
  ``AC-D110.1``–``AC-D110.9``; ``A258``–``A264``; ``R200``–``R207``; and a
  standalone ``Status:`` marker in every pre-existing phase section
  (``P15``–``P31``) plus P32 itself;
* byte-identity against ``git show <meta.baseline_commit>:…`` for the marker
  sentence, the ``Current Tech Stack`` block and the ``AC-D1.3``/``AC-D1.4``
  bodies (the only pre-existing criterion bodies P32's analyst may amend are
  ``AC-D1.1``/``AC-D1.2``) — an exact comparison, no pinned digest, so a later
  authorised change needs no re-pin;
* the delta scope, time-scoped: every changed old-line number in
  ``git diff -U0 <baseline> -- docs/requirements/requirements.md`` lies inside
  the heading-derived D1 block or the appended ``## Phase P32`` section (or the
  hunk is a pure addition at EOF). Once
  ``phase_is_closed(meta["phase"])`` is true it skips with the reason; every
  presence/constant pin stays permanent;
* the live contracts (``AC-D110.6``): ``SS.session_bands``' and
  ``LV.session_regions``' signatures, the three-kind set on an ET fixture,
  ``SESSION_COLORS`` exactly ``{pre, post, overnight}`` with the shipped
  hexes, ``SESSION_ALPHA == 0.10``, ``SESSION_Z == -10``,
  ``SESSION_POST_COLOR == SESSION_COLORS["post"]``, the Python↔JS mirror
  equality, and ``market_calendar.session_windows`` still knowing only
  ``04:00–20:00`` / ``09:30–16:00`` (Q123/A260 — never widened);
* the scope record (``AC-D110.5``): the union of ``git diff --name-only
  <baseline>`` and the untracked files against the P32 allowlist, with exactly
  one shipped ``chart_assets/lwc/`` asset (``overlays.js``; ``*.test.js``
  files are tests, not shipped assets) — also time-scoped;
* the map's P32 note and the slash-free ``(root)`` skeleton row (read-only:
  the map is Plan-owned and this suite never writes a map line), the folded
  ``usage.md`` clauses (magnifier rectangle on both axes, ``Esc`` cancels a
  drag, ``Reset`` clears the pinned price range, the ESC-154 intra-bar bullet
  and its window-scoped pop-out feed claim) and the absence of
  ``docs/pending_doc_sync.md``.

G8 is **owner-run and never claimed here**: whether the grey reads as a
distinct band on the owner's display is asserted by no case in this phase's
suites, by no wave exit and by this record.
"""

from __future__ import annotations

import inspect
import json
import re
import shutil
import subprocess
import textwrap
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from d1_span import d1_block as _d1_block_or_none
from test_d64_batch_gate import phase_is_closed

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = REPO_ROOT / "docs" / "requirements" / "requirements.md"
CODEBASE_MAP = REPO_ROOT / "docs" / "codebase-map.md"
TASK_GRAPH = REPO_ROOT / "docs" / "tasks" / "task-graph.json"
USAGE = REPO_ROOT / "usage.md"
PENDING_DOC_SYNC = REPO_ROOT / "docs" / "pending_doc_sync.md"

#: The Existing Repository marker sentence (R25's standing rule).
MARKER_SENTENCE = "This is an existing repository."

#: ``AC-D110.1``–``AC-D110.9``.
P32_CRITERIA = range(1, 10)

#: The pre-existing phase sections (P15–P31) and P32 itself.
PRE_P32_PHASES = range(15, 32)
P32_PHASE = 32

#: The phase's own assumptions/risks.
ASSUMPTION_NUMBERS = range(258, 265)
RISK_NUMBERS = range(200, 208)

#: The D1 amendment's four session rows, as (open h, open m, close h, close m).
SESSION_ROWS = ((4, 0, 9, 30), (9, 30, 16, 0), (16, 0, 20, 0), (20, 0, 4, 0))

#: The shipped session colours (``AC-D110.6``, A259).
SESSION_COLORS = {"pre": "#f59e0b", "post": "#60a5fa", "overnight": "#a1a1aa"}

#: The four rows the map's P32 note must name (the two new suites included).
MOVED_ROWS = (
    "services/session_service.py",
    "ui/lwc_view.py",
    "chart_assets/lwc/overlays.js",
    "chart_assets/lwc/envelope.test.js",
)
NEW_SUITES = (
    "tests/test_p32_overnight_band.py",
    "tests/test_p32_fence.py",
)

#: The P32 allowlist (``AC-D110.5``). ``docs/`` is matched by prefix.
P32_ALLOWLIST = frozenset(
    {
        "services/session_service.py",
        "ui/lwc_view.py",
        "chart_assets/lwc/overlays.js",
        "chart_assets/lwc/envelope.test.js",
        "tests/test_session_service.py",
        "tests/test_lwc_overlays.py",
        "tests/test_p12_mode_parity.py",
        "tests/test_d48_presentation.py",
        "tests/test_p32_overnight_band.py",
        "tests/test_p32_fence.py",
        "tests/test_d64_batch_gate.py",
        "tests/d1_span.py",
        "tests/test_p32_d1_span.py",
        "tests/test_d60_follow_offset.py",
        "tests/test_p20_proxy_guard.py",
        "tests/test_p14_cache_guard.py",
        "tests/test_p15_surfacing.py",
        "tests/test_p31_fence.py",
        "usage.md",
    }
)

#: Exactly one shipped ``chart_assets/lwc/`` asset moves (``*.test.js`` are tests).
SHIPPED_LWC_ASSETS = frozenset({"chart_assets/lwc/overlays.js"})

#: P33-only paths: they must never leak into the P32 allowlist.
P33_ONLY_PATHS = (
    "services/backfill_service.py",
    "ibkr/pacing.py",
    "tests/test_p33_data_path.py",
    "tests/test_p33_fence.py",
)

#: Phrases that would amount to a G8 claim if asserted.
G8_CLAIM_PATTERN = re.compile(
    r"owner'?s display|reads as a distinct band|on-screen grey|grey reads",
    re.IGNORECASE,
)


# ── helpers ────────────────────────────────────────────────────────────────

def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _meta() -> dict:
    graph = json.loads(_text(TASK_GRAPH))
    meta = graph.get("meta") or {}
    assert isinstance(meta, dict), "task-graph.json meta must be an object"
    return meta


def _git_show(rel: str) -> str:
    """The baseline commit's copy of ``rel`` — no pinned digest, no HEAD."""
    baseline = _meta().get("baseline_commit")
    assert isinstance(baseline, str) and baseline.strip(), (
        "docs/tasks/task-graph.json has no meta.baseline_commit: the phase's "
        "declared base is required here"
    )
    completed = subprocess.run(
        ["git", "show", f"{baseline.strip()}:{rel}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"git show {baseline}:{rel} failed: {completed.stderr.strip()}"
    )
    return completed.stdout


def _d1_required(text: str) -> dict:
    """The ``### D1 …`` heading's body, via the one shared boundary rule.

    Thin assert-non-None wrapper over ``tests/d1_span.py::d1_block``; it owns
    no boundary rule of its own.
    """
    block = _d1_block_or_none(text)
    assert block is not None, "no heading names the D1 decision block"
    return block


def _section(text: str, start_marker: str, end_pattern: str) -> str:
    """The slice from ``start_marker`` to the next ``end_pattern`` match."""
    start = text.index(start_marker)
    rest = text[start + len(start_marker):]
    match = re.search(end_pattern, rest, re.M)
    return rest[: match.start()] if match else rest


def _line_containing(text: str, needle: str) -> str:
    for line in text.splitlines():
        if needle in line:
            return line
    raise AssertionError(f"no line contains {needle!r}")


def _criterion_body(text: str, ident: str) -> str:
    """``AC-D1.3``/``AC-D1.4``'s body: the marker to the next criterion/heading.

    The same extractor runs on the baseline copy and the working tree, so an
    unchanged body compares byte-equal and an edited one cannot hide.
    """
    start_match = re.search(rf"\*\*{re.escape(ident)}\b", text)
    assert start_match, f"{ident} marker missing from requirements.md"
    tail = text[start_match.start():]
    next_match = re.search(
        r"\n\s*(?:[-*]\s+)?\*\*AC-D1\.\d+\b", tail[1:]
    )
    if next_match is None:
        # The next bold label (``**Edge Cases:**`` etc.) closes the body too.
        next_match = re.search(r"\n\s*\*\*[^*\n]+:\*\*", tail[1:])
    if next_match is None:
        next_match = re.search(r"\n#{1,6} ", tail[1:])
    end = 1 + next_match.start() if next_match else len(tail)
    return tail[:end].strip("\n")


def _window_pattern(open_h: int, open_m: int, close_h: int, close_m: int):
    """A session window with either the table's comma or a tolerant dash."""
    return re.compile(
        rf"{open_h:02d}:{open_m:02d}\s*(?:[–—−-]|,)\s*"
        rf"{close_h:02d}:{close_m:02d}"
    )


def _et_ts(day: date, hour: int, minute: int = 0) -> int:
    """An ET wall-clock instant through ``ZoneInfo`` (never a fixed offset)."""
    zone = ZoneInfo("America/New_York")
    return int(
        datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
        .timestamp()
    )


def _fixture_bars():
    """A single ET day covering pre, post and both overnight tails."""
    from data.models import Bar

    day = date(2026, 12, 8)  # a Tuesday: pre, RTH, post, overnight all present
    instants = (
        _et_ts(day, 0, 30),
        _et_ts(day, 5, 0),
        _et_ts(day, 8, 0),
        _et_ts(day, 10, 0),
        _et_ts(day, 15, 0),
        _et_ts(day, 18, 0),
        _et_ts(day, 20, 30),
        _et_ts(day, 23, 0),
    )
    return [Bar("FENCE", "5 mins", ts, 1.0, 1.0, 1.0, 1.0, 1.0) for ts in instants]


def _run_git(*args: str) -> set[str]:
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


def _skip_if_delta_closed(what: str) -> None:
    """Q-98: only the fixed-baseline delta cases are phase-scoped."""
    meta = _meta()
    phase = str(meta.get("phase") or "")
    if phase != "P32":
        pytest.skip(
            f"{what}: phase-scoped delta record; task graph phase is {phase!r}"
        )
    if phase_is_closed(phase):
        pytest.skip(
            "P32 phase is closed: docs/code_review/review_log_P32.md ends with "
            "'Status: REVIEW_COMPLETE'. The phase delta is a fixed record and "
            "later authorised deltas are governed by their own "
            "docs/build/quick/Q-*.md specs, not by this fixed-baseline fence; "
            "every presence and constant pin still runs."
        )
    if shutil.which("git") is None:  # pragma: no cover - environment guard
        pytest.skip("git not available")


def _graph_declared_breaches(graph_path) -> list[str]:
    """Graph-declared paths absent from ``P32_ALLOWLIST`` (``docs/`` excluded).

    Pure over the graph file it is handed, so the mechanism stays live under a
    later phase's graph via a synthetic P32-shaped fixture.
    """
    graph = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    tasks = graph.get("tasks") or ()
    if isinstance(tasks, dict):
        tasks = tasks.values()
    declared = {
        path
        for task in tasks
        if isinstance(task, dict)
        for path in task.get("touches_files") or ()
    }
    return sorted(
        path
        for path in declared
        if not (path in P32_ALLOWLIST or path.startswith("docs/"))
    )


# ── P32-T4-01 / AC-D110.9 — the record's markers ──────────────────────────

def test_existing_repository_marker_and_current_tech_stack_are_present():
    text = _text(REQUIREMENTS)
    assert MARKER_SENTENCE in text, "Existing Repository marker sentence gone"

    # The section itself, not merely a mention of its name.
    assert re.search(r"(?m)^\*\*Current Tech Stack:\*\*", text), (
        "**Current Tech Stack:** section heading missing"
    )
    stack = _section(text, "**Current Tech Stack:**", r"(?m)^## ")
    assert "Lightweight Charts" in stack, (
        "Current Tech Stack no longer names Lightweight Charts"
    )
    assert "pyqtgraph is NOT part of the stack" in stack, (
        "Current Tech Stack no longer states the one active engine"
    )


def test_the_d1_four_session_rows_are_present():
    text = _text(REQUIREMENTS)
    block = _d1_required(text)
    body = block["text"]

    for open_h, open_m, close_h, close_m in SESSION_ROWS:
        pattern = _window_pattern(open_h, open_m, close_h, close_m)
        assert pattern.search(body), (
            f"D1 block {block['title']!r} is missing the session window "
            f"{open_h:02d}:{open_m:02d}-{close_h:02d}:{close_m:02d}"
        )

    for kind, colour in SESSION_COLORS.items():
        assert colour in body, (
            f"D1 block is missing the {kind} colour {colour}"
        )
    assert re.search(r"0\.10\b|10%\s*opacity", body), (
        "D1 block is missing the shared 0.10 alpha"
    )

    # The P32 amendment table states the full four-row contract, including the
    # numeric alpha and z the D1 prose spells as "10% opacity".
    amendment = _section(
        text, "### D1 amendment (P32", r"(?m)^### "
    )
    for open_h, open_m, close_h, close_m in SESSION_ROWS:
        pattern = _window_pattern(open_h, open_m, close_h, close_m)
        assert pattern.search(amendment), (
            "the D1 amendment table is missing the session window "
            f"{open_h:02d}:{open_m:02d}-{close_h:02d}:{close_m:02d}"
        )
    for kind, colour in SESSION_COLORS.items():
        assert colour in amendment, (
            f"the D1 amendment table is missing the {kind} colour {colour}"
        )
    assert "0.10" in amendment, "the D1 amendment table is missing 0.10 alpha"
    assert re.search(r"(?:-|−)\s*10\b", amendment), (
        "the D1 amendment table is missing the -10 z"
    )


def test_d1_and_d110_acceptance_criteria_are_present():
    text = _text(REQUIREMENTS)
    for suffix in (1, 2, 5):
        assert re.search(rf"\*\*AC-D1\.{suffix}\b", text), (
            f"AC-D1.{suffix} missing"
        )
    for suffix in P32_CRITERIA:
        assert re.search(rf"\*\*AC-D110\.{suffix}\b", text), (
            f"AC-D110.{suffix} missing"
        )


def test_assumption_and_risk_ranges_are_present():
    text = _text(REQUIREMENTS)

    missing_assumptions = [
        n
        for n in ASSUMPTION_NUMBERS
        if not re.search(rf"(?m)^(?:\| A{n}(?=[ |—])|- \*\*A{n} —)", text)
    ]
    assert not missing_assumptions, (
        f"A258–A264 ids missing: {missing_assumptions}"
    )

    missing_risks = [
        n
        for n in RISK_NUMBERS
        if not re.search(rf"(?m)^(?:\| R{n}(?=[ |—])|- \*\*R{n} —)", text)
    ]
    assert not missing_risks, f"R200–R207 ids missing: {missing_risks}"


def test_every_pre_existing_phase_status_marker_is_present():
    text = _text(REQUIREMENTS)
    lines = text.splitlines()

    phase_starts = [
        (index, int(match.group(1)))
        for index, line in enumerate(lines, 1)
        for match in [re.match(r"^## Phase P(\d+)\b", line)]
        if match
    ]
    by_phase = {number: index for index, number in phase_starts}
    for phase in PRE_P32_PHASES:
        assert phase in by_phase, f"## Phase P{phase} heading missing"

    for position, (start, number) in enumerate(phase_starts):
        if number >= P32_PHASE:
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

    assert P32_PHASE in by_phase, "## Phase P32 heading missing"
    p32 = "\n".join(lines[by_phase[P32_PHASE] - 1:])
    assert re.search(r"(?m)^Status:", p32), "P32 lost its Status: marker"


# ── P32-T4-02 / AC-D110.9 — byte-identity against the baseline commit ─────

def test_marker_stack_and_d1_criteria_bodies_are_byte_identical_to_baseline():
    current = _text(REQUIREMENTS)
    baseline = _git_show("docs/requirements/requirements.md")

    assert _line_containing(current, MARKER_SENTENCE) == _line_containing(
        baseline, MARKER_SENTENCE
    ), "the Existing Repository marker sentence was reworded"

    current_stack = _section(current, "**Current Tech Stack:**", r"(?m)^## ")
    baseline_stack = _section(baseline, "**Current Tech Stack:**", r"(?m)^## ")
    assert current_stack == baseline_stack, (
        "the Current Tech Stack block is not byte-identical to "
        "meta.baseline_commit"
    )

    for ident in ("AC-D1.3", "AC-D1.4"):
        assert _criterion_body(current, ident) == _criterion_body(
            baseline, ident
        ), f"{ident}'s body is not byte-identical to meta.baseline_commit"


# ── P32-T4-03 / AC-D110.9-SCOPE — the heading-derived delta scope ─────────

def test_the_requirements_delta_is_confined_to_d1_and_the_p32_section():
    _skip_if_delta_closed("requirements delta scope")

    baseline = _git_show("docs/requirements/requirements.md")
    baseline_lines = baseline.splitlines()
    d1 = _d1_required(baseline)
    allowed = set(range(d1["start"], d1["end"] + 1))

    diff = subprocess.run(
        [
            "git",
            "diff",
            "-U0",
            str(_meta()["baseline_commit"]),
            "--",
            "docs/requirements/requirements.md",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert diff.returncode == 0, f"git diff failed: {diff.stderr.strip()}"

    hunk = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    changed: set[int] = set()
    bad_additions: list[str] = []
    for line in diff.stdout.splitlines():
        match = hunk.match(line)
        if match is None:
            continue
        old_start = int(match.group(1))
        old_count = int(match.group(2) or 1)
        if old_count == 0:
            # A pure insertion: legal inside the D1 block (AC-D1.5 is added
            # there) or at EOF (the appended P32 section).
            inside_d1 = d1["start"] - 1 <= old_start <= d1["end"]
            at_eof = old_start >= len(baseline_lines)
            if not (inside_d1 or at_eof):
                bad_additions.append(line)
            continue
        changed.update(range(old_start, old_start + old_count))

    outside = sorted(changed - allowed)
    assert not outside, (
        "requirements delta touched old lines outside the D1 block "
        f"({d1['start']}-{d1['end']}, {d1['title']!r}) or the appended P32 "
        f"section: lines {outside[:20]}"
    )
    assert not bad_additions, (
        "requirements delta inserted lines before EOF (not the appended P32 "
        f"section): {bad_additions[:5]}"
    )


# ── P32-T4-04 / AC-D110.6 — the live contract pins ────────────────────────

def test_the_contract_signatures_and_constants_are_pinned():
    from services import session_service as SS
    from ui import lwc_view as LV

    assert list(inspect.signature(SS.session_bands).parameters) == [
        "bars",
        "timeframe",
    ], "session_bands' signature moved"

    assert list(inspect.signature(SS.session_bands_for_range).parameters) == [
        "t_min",
        "t_max",
        "timeframe",
    ], "session_bands_for_range's signature moved"

    regions = inspect.signature(LV.session_regions)
    assert list(regions.parameters) == [
        "bars",
        "plotted",
        "timeframe",
        "ext_hours",
        "symbol",
    ], "session_regions' signature moved"
    assert regions.parameters["symbol"].default is None

    assert LV.SESSION_COLORS == SESSION_COLORS, (
        f"SESSION_COLORS moved: {LV.SESSION_COLORS!r}"
    )
    assert LV.SESSION_ALPHA == 0.10, "SESSION_ALPHA moved"
    assert LV.SESSION_Z == -10, "SESSION_Z moved"
    assert LV.SESSION_POST_COLOR == LV.SESSION_COLORS["post"], (
        "SESSION_POST_COLOR is no longer the post colour"
    )


def test_the_golden_fixture_yields_the_three_kind_set():
    from services.session_service import session_bands

    bands = session_bands(_fixture_bars(), "5 mins")
    kinds = [band["kind"] for band in bands]
    assert set(kinds) == {"pre", "post", "overnight"}, (
        f"the live service no longer yields the three-kind set: {kinds}"
    )
    assert kinds == ["overnight", "pre", "post", "overnight"], (
        f"the ET-day fixture's band sequence moved: {kinds}"
    )
    start_ts = [band["start_ts"] for band in bands]
    assert start_ts == sorted(start_ts), (
        "the emitted bands are no longer sorted by start_ts"
    )


def test_the_python_and_js_session_colour_tables_agree():
    js_path = REPO_ROOT / "chart_assets" / "lwc" / "overlays.js"
    source = _text(js_path)
    match = re.search(r"SESSION_COLORS\s*=\s*\{([^}]*)\}", source)
    assert match, "overlays.js has no SESSION_COLORS object literal"
    pairs = re.findall(r'(\w+)\s*:\s*"(#[0-9a-fA-F]{6})"', match.group(1))
    js_colors = dict(pairs)

    from ui import lwc_view as LV

    assert js_colors == LV.SESSION_COLORS, (
        "the JS SESSION_COLORS mirror disagrees with Python: "
        f"js={js_colors!r} py={LV.SESSION_COLORS!r}"
    )


def test_market_calendar_session_windows_is_not_widened():
    from services.market_calendar import session_windows

    zone = ZoneInfo("America/New_York")
    day = date(2026, 12, 8)

    def times(window: dict) -> tuple:
        start = datetime.fromtimestamp(window["start_ts"], tz=zone).timetuple()
        end = datetime.fromtimestamp(window["end_ts"], tz=zone).timetuple()
        return (start.tm_hour, start.tm_min), (end.tm_hour, end.tm_min)

    ext = session_windows(_et_ts(day, 0), _et_ts(day, 23, 59), True)
    assert ext, "session_windows(ext_hours=True) returned no window"
    assert {times(window) for window in ext} == {((4, 0), (20, 0))}, (
        f"the ETH session window was widened: {[times(w) for w in ext]!r}"
    )

    rth = session_windows(_et_ts(day, 0), _et_ts(day, 23, 59), False)
    assert rth, "session_windows(ext_hours=False) returned no window"
    assert {times(window) for window in rth} == {((9, 30), (16, 0))}, (
        f"the RTH session window moved: {[times(w) for w in rth]!r}"
    )

    # A window that starts only at 20:00 (the overnight shape) is not known.
    for window in ext + rth:
        start, end = times(window)
        assert start != (20, 0), "session_windows learned a 20:00 open (Q123 trap)"
        assert end != (4, 0), "session_windows learned a 04:00 close (Q123 trap)"


# ── P32-T4-05 / AC-D110.5 — the scope record ──────────────────────────────

def test_the_delta_scope_is_inside_the_p32_allowlist():
    _skip_if_delta_closed("delta scope record")

    baseline = str(_meta()["baseline_commit"])
    scope = _run_git("diff", "--name-only", baseline)
    scope |= _run_git("ls-files", "--others", "--exclude-standard")

    breaches = sorted(
        path
        for path in scope
        if not (path in P32_ALLOWLIST or path.startswith("docs/"))
    )
    assert not breaches, f"P32 scope breach (outside the allowlist): {breaches}"

    changed_lwc = sorted(
        path for path in scope if path.startswith("chart_assets/lwc/")
    )
    shipped = {
        path
        for path in changed_lwc
        if not path.rsplit("/", 1)[-1].endswith(".test.js")
    }
    assert shipped == SHIPPED_LWC_ASSETS, (
        "exactly one shipped chart_assets/lwc/ asset (overlays.js) may move; "
        f"changed: {changed_lwc}"
    )

    # No data-path, fetch, planner, pacing or market-calendar file moved: the
    # allowlist itself proves that, and the required delta names are present.
    required = {
        "services/session_service.py",
        "ui/lwc_view.py",
        "chart_assets/lwc/overlays.js",
        "tests/test_p32_overnight_band.py",
    }
    missing = sorted(required - scope)
    assert not missing, f"P32 required paths absent from the delta: {missing}"


def test_the_p32_allowlist_covers_the_graph_declared_paths():
    """The hardcoded allowlist is a superset of the graph's declared paths.

    ``AC-D110.5`` names ``tests/test_d64_batch_gate.py``: the gate is a test
    file, so it joins ``P32_ALLOWLIST`` while ``SHIPPED_LWC_ASSETS`` stays
    exactly ``{"chart_assets/lwc/overlays.js"}``. The allowlist-constant pins
    are permanent; the live graph-declared comparison is phase-scoped (Q-98):
    a later phase's graph declares paths that belong to that phase, not to
    P32, so only the synthetic P32-shaped fixture drives the decision there.
    """
    # Permanent, phase-independent pins run before any skip.
    assert "tests/test_d64_batch_gate.py" in P32_ALLOWLIST, (
        "the gate file is not admitted as a test path"
    )
    assert SHIPPED_LWC_ASSETS == frozenset({"chart_assets/lwc/overlays.js"}), (
        "SHIPPED_LWC_ASSETS must stay exactly the one shipped overlay asset"
    )
    assert P32_ALLOWLIST.isdisjoint(P33_ONLY_PATHS), (
        "a P33-only path leaked into the frozen P32 allowlist: "
        f"{sorted(P32_ALLOWLIST & set(P33_ONLY_PATHS))}"
    )

    _skip_if_delta_closed("graph-declared path allowlist")
    assert _graph_declared_breaches(TASK_GRAPH) == []


# ── P33-T19 — the allowlist decision stays live on a synthetic P32 graph ──

def test_the_allowlist_decision_is_live_on_a_synthetic_p32_graph(tmp_path):
    """A P32-shaped graph names the disallowed path; an all-allowlisted one none."""
    graph = {
        "meta": {"phase": "P32"},
        "tasks": [
            {
                "id": "P32-SYN1",
                "touches_files": [
                    "tests/test_p32_fence.py",
                    "tests/test_p33_new.py",
                    "docs/plan.md",
                ],
            },
            {
                "id": "P32-SYN2",
                "touches_files": ["ui/lwc_view.py"],
            },
        ],
    }
    path = tmp_path / "task-graph.json"
    path.write_text(json.dumps(graph), encoding="utf-8")
    assert _graph_declared_breaches(path) == ["tests/test_p33_new.py"]

    graph["tasks"] = [
        {
            "id": "P32-SYN1",
            "touches_files": [
                "tests/test_p32_fence.py",
                "ui/lwc_view.py",
            ],
        }
    ]
    path.write_text(json.dumps(graph), encoding="utf-8")
    assert _graph_declared_breaches(path) == []


def test_the_live_graph_case_skips_naming_its_phase_when_not_p32():
    """Under the P33 graph the live case skips, naming `P33`, and never fails."""
    if str(_meta().get("phase") or "") == "P32":
        pytest.skip("the live task graph is P32; the phase-mismatch path is moot")
    with pytest.raises(pytest.skip.Exception) as excinfo:
        _skip_if_delta_closed("graph-declared path allowlist")
    assert "P33" in str(excinfo.value)


# ── P32-T4-06 / MAP-P32 & DOCFOLD-P32 — the map and the doc folds ────────

def test_the_map_carries_the_p32_note_read_only():
    text = _text(CODEBASE_MAP)
    note_start = text.index("P32 note (2026-12-11)")
    note_end = text.index("<!-- MAP-SKELETON:BEGIN -->")
    note = text[note_start:note_end]
    flat = " ".join(note.split())

    for rel in MOVED_ROWS:
        assert rel in note, f"P32 map note does not name the moved row {rel}"
    for rel in NEW_SUITES:
        name = rel.rsplit("/", 1)[-1]
        assert name in note, f"P32 map note does not name the new suite {rel}"

    # The one shipped-asset line, the no-new-module statement and G8's record.
    assert "one" in flat and "shipped" in flat and "overlays.js" in flat, (
        "P32 map note lost its one-shipped-asset line"
    )
    assert "no production module" in flat, (
        "P32 map note lost its no-new-module statement"
    )
    assert "G8 is owner-run and not claimed" in flat, (
        "P32 map note lost the G8 no-claim sentence"
    )

    # A refresh appends, never replaces; the skeleton's root row is slash-free.
    for marker in ("P6 note", "P25 note", "P30 note", "P31 note"):
        assert marker in text, f"prior annotation lost: {marker}"
    assert "(root)/" not in text, "the module skeleton's root row is slash-suffixed"
    assert re.search(r"(?m)^- `\(root\)` —", text), (
        "the module skeleton has no slash-free `(root)` row"
    )


def test_usage_carries_the_zoom_and_esc154_clauses_and_no_pending_sync():
    text = _text(USAGE)

    controls = _section(text, "### Chart Controls & Pan / Zoom", r"(?m)^### ")
    assert "drag a **rectangle** on the chart to zoom into it on **both axes**" in (
        controls
    ), "Chart Controls no longer say the magnifier zooms a rectangle on both axes"
    assert "`Esc` cancels it and leaves the view where it was" in controls, (
        "Chart Controls no longer say Esc cancels an in-progress drag without "
        "moving the view"
    )
    assert "Reset also clears any pinned price range and restores autoscale" in (
        controls
    ), "Chart Controls no longer state Reset clears the pinned price range"

    load = _section(text, "### Load a Chart", r"(?m)^### ")
    assert "forming candle moves with each trade" in load, (
        "Load a Chart lost the ESC-154 intra-bar bullet (the forming candle "
        "moves with each trade)"
    )
    assert "arriving 5-second bar completes the candle" in load, (
        "Load a Chart lost the ESC-154 bullet's completing-bar clause"
    )
    popout = _section(text, "### Pop-out Charts", r"(?m)^### ")
    assert "every window on a symbol shares that symbol's feeds" in popout, (
        "the pop-out feed claim is no longer scoped to windows"
    )

    assert not PENDING_DOC_SYNC.exists(), (
        "docs/pending_doc_sync.md still exists; its entry is folded and the "
        "file must be deleted"
    )


# ── P32-T4-07 / G8-NOCLAIM — G8 is named, never claimed ───────────────────

def test_g8_is_named_as_owner_run_and_claimed_by_no_case():
    fence_source = Path(__file__).read_text(encoding="utf-8")
    assert "G8" in fence_source, "the fence no longer records G8"
    assert "owner-run" in fence_source, "G8 is not recorded as owner-run"
    assert re.search(r"never claimed|not claimed", fence_source), (
        "G8 is not recorded as not claimed"
    )

    phase_suites = [
        Path(__file__),
        REPO_ROOT / "tests" / "test_p32_overnight_band.py",
    ]
    assert phase_suites[1].is_file(), (
        "tests/test_p32_overnight_band.py is missing from the phase"
    )

    claims: list[str] = []
    for path in phase_suites:
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            stripped = line.strip()
            if stripped.startswith("assert") and G8_CLAIM_PATTERN.search(line):
                claims.append(f"{path.name}:{lineno}: {stripped}")
    assert not claims, (
        "a phase suite asserts a G8 live-display claim (G8 is owner-run and "
        f"never claimed): {claims}"
    )

    # The band evidence suite names the three kinds, so the no-claim scan is
    # over the real suite rather than a placeholder.
    band_source = phase_suites[1].read_text(encoding="utf-8")
    assert textwrap.dedent(band_source).strip(), "the band suite is empty"
