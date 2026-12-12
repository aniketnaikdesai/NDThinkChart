"""P22-T5 (D64 batch gate, AC-D64.2 / AC-D64.3).

Joint-behaviour gate over P22-T1..T4. Edits no production file.

- P22-T5-AC1 (AC-D64.3, integration): D41-D60 sections with reversals, the
  Existing Repository marker sentence and the Current Tech Stack are
  present; the D41-D60 span is byte-identical to HEAD; and every removed old
  line of the requirements diff maps into HEAD's amendable region — the
  ``### D1`` block plus every ``## Phase P<n>`` section with ``n >= 32`` —
  whose working-tree D1 copy still carries its four session rows, three
  colours and ``AC-D1.1``-``AC-D1.4``. The owner-authorised in-place
  amendments are admitted without loosening the guard: a D41-D60 reword, an
  out-of-region removal, or a blanket D1 deletion still fails
  (AC-D64.3-D1AMEND).
- P22-T5-AC2 (AC-D64.2, shared-seam record): DG114 names the CONFIRMED shared
  seam - one live tz apply path closing both D62 and D64 - with axisProbe
  evidence; DG115/DG116 are closed with the dispositions recorded below.
  Nothing is assumed.
- P22-T5-AC3 (green gate + guard adjudication): the 2 P21-deferred guard
  failures (test_p20_t3_ac2_history_intact, test_p21_t3_ac2_history_intact)
  are adjudicated as RE-PIN (byte-identity assertions intact and green on the
  P22 baseline - verified, never weakened) with the narrowed section pins
  above carrying the history-intact property forward; the P22 page formatter
  core is green via node --test. Full offscreen + node green is established
  by the suite run this file ships in.

P30-T6 repaired DG116's scope fence: it compares ``tests/`` against the
phase's declared base (``docs/tasks/task-graph.json``'s
``meta.baseline_commit``) and flags only paths outside the phase's declared
``tests/`` footprint (the ``tests/`` subset of every task's
``touches_files``). No hardcoded base and no hardcoded path list, so P31+
keeps working; untracked files never appear in ``git diff`` and stay out of
scope, exactly as before.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from d1_span import AMENDABLE_PHASE_FLOOR as _AMENDABLE_FLOOR
from d1_span import amendable_line_numbers as _amendable_lines
from d1_span import d1_block as _d1_block
from d1_span import removed_old_lines as _removed_lines

REPO = Path(__file__).resolve().parent.parent
REQ = REPO / "docs" / "requirements" / "requirements.md"
GAPS = REPO / "docs" / "requirements" / "design_gaps.md"
LWC_DIR = REPO / "chart_assets" / "lwc"
GRAPH = REPO / "docs" / "tasks" / "task-graph.json"

#: P30's D19/D20 fixtures must never enter the phase footprint (DG116).
D19_D20_FIXTURES = frozenset({
    "tests/test_toolbar_scroll_d19.py",
    "tests/test_toolbar_d20.py",
})

MARKER_SENTENCE = "This is an existing repository."

#: A phase is closed only when its review log's last non-empty line is this.
PHASE_CLOSED_MARKER = "Status: REVIEW_COMPLETE"


def _git(*args):
    proc = subprocess.run(
        ["git", *args],
        capture_output=True, text=True, cwd=str(REPO),
    )
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr.strip()}"
    return proc.stdout


# -- phase-relative scope fence (P30-T6 repair of DG116) --------------------


def _phase_graph(graph_path: Path = GRAPH) -> tuple[str, frozenset[str]]:
    """(meta.baseline_commit, every task's tests/ touches_files) — the phase's declared base + test footprint."""
    data = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    meta = data.get("meta") or {}
    base = meta.get("baseline_commit")
    assert isinstance(base, str) and base.strip(), (
        "docs/tasks/task-graph.json has no meta.baseline_commit: the phase's "
        "declared base is required here and HEAD is never a substitute"
    )
    allowlist = frozenset(
        path
        for task in data.get("tasks") or ()
        for path in task.get("touches_files") or ()
        if path.startswith("tests/")
    )
    return base.strip(), allowlist


def _phase_test_allowlist(graph_path: Path = GRAPH) -> frozenset[str]:
    """The phase's declared ``tests/`` footprint, read from the task graph."""
    return _phase_graph(graph_path)[1]


def _phase_id(graph_path: Path = GRAPH) -> str:
    """``meta.phase`` off the task graph (empty string when absent)."""
    data = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    return str((data.get("meta") or {}).get("phase") or "")


def phase_is_closed(phase: str, repo: Path = REPO) -> bool:
    """True only when the phase's review log *ends* with the close marker.

    The phase-scoped fences guard the phase's own delta while the phase is
    open. Once ``docs/code_review/review_log_<phase>.md``'s last non-empty
    line is exactly ``Status: REVIEW_COMPLETE`` the delta is a fixed record
    and later authorised deltas are governed by their own quick-task specs
    (``docs/build/quick/Q-*.md``), not by the phase fence.

    A missing log, an empty log, or any other tail (for example
    ``Status: CHANGES_REQUIRED``) leaves the phase OPEN, so the fence runs
    exactly as it did before.
    """
    name = (phase or "").strip()
    if not name:
        return False
    log = Path(repo) / "docs" / "code_review" / f"review_log_{name}.md"
    if not log.is_file():
        return False
    lines = [
        line.strip()
        for line in log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return bool(lines) and lines[-1] == PHASE_CLOSED_MARKER


def _breaches_from_names(names, allowlist: frozenset[str]) -> list[str]:
    """Sorted ``tests/`` paths named by a diff and absent from ``allowlist``."""
    return sorted({
        name.strip()
        for name in names
        if name.strip().startswith("tests/") and name.strip() not in allowlist
    })


def _scope_breaches(
    repo: Path, base: str, allowlist: frozenset[str]
) -> list[str]:
    """Sorted `tests/` paths that differ from `base` and are not in `allowlist` (untracked files never appear in git diff)."""
    proc = subprocess.run(
        ["git", "diff", "--name-only", base, "--", "tests/"],
        capture_output=True, text=True, cwd=str(repo),
    )
    assert proc.returncode == 0, (
        f"git diff against phase base {base!r} failed: {proc.stderr.strip()}"
    )
    return _breaches_from_names(proc.stdout.splitlines(), allowlist)


# -- P22-T5-AC1: history intact (AC-D64.3 / AC-D64.3-D1AMEND) --------------

#: The D1 session table's four rows, three colours and criteria. The gate pins
#: them in the working tree so deleting the whole block cannot pass vacuously.
D1_SESSION_NAMES = ("Pre", "RTH", "Post", "Overnight")
D1_COLOURS = ("#f59e0b", "#60a5fa", "#a1a1aa")
D1_CRITERIA = ("AC-D1.1", "AC-D1.2", "AC-D1.3", "AC-D1.4")

#: The pre-P22 history span: the ``### D41`` heading up to ``## Phase P22``.
D41_START = r"^### D41\b"
P22_START = r"^## Phase P22\b"


def _span_between(text: str, start_pattern: str, end_pattern: str) -> str | None:
    """The text from the first ``start_pattern`` heading up to the next ``end_pattern``."""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if re.match(start_pattern, line)),
        None,
    )
    if start is None:
        return None
    end = next(
        (
            i
            for i, line in enumerate(lines)
            if i > start and re.match(end_pattern, line)
        ),
        None,
    )
    if end is None:
        return None
    return "\n".join(lines[start:end])






def _p22_history_breaches(
    head_text: str,
    worktree_text: str,
    removed: list[tuple[int, str]],
) -> list[str]:
    """The AC-D64.3-D1AMEND assertion set, returned as named breaches.

    P32's owner-authorised amendment changes D1 in place, so "requirements.md
    is append-only forever" is no longer the property under test. The original
    intent — no pre-P22 wording touched — is kept three ways:

    * the D41-D60 span is byte-identical between HEAD and the working tree;
    * every removed old line of the diff maps into HEAD's amendable region —
      the ``### D1`` block plus every ``## Phase P<n>`` section with
      ``n >= 32`` (the phase records a later phase may amend in place, so a
      P32/P33 removal is admitted without a per-phase carve-out);
    * the working-tree D1 block still carries its four session rows, three
      colours and ``AC-D1.1``-``AC-D1.4`` (a blanket deletion cannot pass
      because every removed line falls inside the vanished span).

    Pure over its arguments (no globals, no subprocess) so the synthetic
    fixture test can drive each red independently.
    """
    breaches: list[str] = []

    head_span = _span_between(head_text, D41_START, P22_START)
    tree_span = _span_between(worktree_text, D41_START, P22_START)
    if head_span is None:
        breaches.append("HEAD's copy has no `### D41` … `## Phase P22` history span")
    elif tree_span is None:
        breaches.append(
            "the working tree has no `### D41` … `## Phase P22` history span"
        )
    elif head_span != tree_span:
        head_lines = head_span.splitlines()
        tree_lines = tree_span.splitlines()
        detail = "the working tree span is a prefix of HEAD's"
        for index, new_line in enumerate(tree_lines):
            old_line = head_lines[index] if index < len(head_lines) else "<missing>"
            if index >= len(head_lines) or new_line != old_line:
                detail = f"working tree {new_line!r} != HEAD {old_line!r}"
                break
        breaches.append(f"the D41-D60 history span was reworded: {detail}")

    allowed = _amendable_lines(head_text)
    if allowed is None:
        breaches.append("HEAD's copy has no `### D1` session block")
    else:
        outside = [
            (number, line) for number, line in removed if number not in allowed
        ]
        if outside:
            summary = "; ".join(
                f"old line {number}: {line!r}" for number, line in outside[:5]
            )
            breaches.append(
                "removed old line(s) outside the amendable region (HEAD's "
                f"`### D1` block plus `## Phase P<n>` sections with "
                f"n >= {_AMENDABLE_FLOOR}): " + summary
            )

    tree_d1 = _d1_block(worktree_text)
    if tree_d1 is None:
        breaches.append("the working tree's `### D1` session block is missing")
    else:
        body = tree_d1["text"]
        missing_names = [name for name in D1_SESSION_NAMES if name not in body]
        missing_colours = [colour for colour in D1_COLOURS if colour not in body]
        missing_criteria = [
            ident
            for ident in D1_CRITERIA
            if not re.search(rf"\*\*{re.escape(ident)}\b", body)
        ]
        if missing_names:
            breaches.append(
                f"the working tree's D1 block lost session row(s): {missing_names}"
            )
        if missing_colours:
            breaches.append(
                f"the working tree's D1 block lost colour(s): {missing_colours}"
            )
        if missing_criteria:
            breaches.append(
                f"the working tree's D1 block lost criteria: {missing_criteria}"
            )
    return breaches


def test_p22_t5_ac1_history_intact():
    """D41-D60 history intact; the owner-authorised D1-only amendment admitted."""
    assert REQ.is_file(), "docs/requirements/requirements.md missing"
    text = REQ.read_text(encoding="utf-8")
    assert MARKER_SENTENCE in text, "Existing Repository marker sentence gone"
    assert "Current Tech Stack" in text, "Current Tech Stack block gone"
    # D41-D53 land as `### D<N>` sections; D54-D60 land as `## Phase` /
    # `#### Journey` headings (the P20-T3-AC2 / P21-T3-AC2 convention).
    missing = [n for n in range(41, 61)
               if not re.search(rf"(?m)^#{{2,4}}\s+.*\bD{n}\b", text)]
    assert not missing, f"requirement sections missing: {missing}"
    assert re.search(r"(?i)reversal", text), "reversal record missing"
    # P32 amends D1 in place by owner decision, so the blanket
    # "no removed line" check is replaced by span byte-identity, D1-only
    # removal attribution, and the D1 block's own pins (AC-D64.3-D1AMEND).
    rel = "docs/requirements/requirements.md"
    head_text = _git("show", f"HEAD:{rel}")
    removed = _removed_lines(_git("diff", "-U0", "HEAD", "--", rel), rel)
    breaches = _p22_history_breaches(head_text, text, removed)
    assert not breaches, (
        "pre-P22 requirements wording touched (AC-D64.3-D1AMEND):\n"
        + "\n".join(breaches)
    )


#: A minimal requirements record for the synthetic git fixtures: a D1 block
#: with the four session rows, a D2 heading, the D41–D60 span and the P22
#: heading that closes it.
FIXTURE_REQUIREMENTS = """\
# Requirements

This is an existing repository.

**Current Tech Stack:** Python 3.11, Lightweight Charts.

### D1 — No RTH / ETH session shading on chart
- Sessions: Pre `[04:00, 09:30)`, RTH `[09:30, 16:00)`, Post `[16:00, 20:00)`, Overnight `[20:00, 04:00)`.
- Colours: Pre `#f59e0b`; Post `#60a5fa`; Overnight `#a1a1aa`.
- **AC-D1.1** pre-market is orange.
- **AC-D1.2** no pre/post/overnight bands.
- **AC-D1.3** no bands on `1 day`.
- **AC-D1.4** bands pinned to the actual ET instants.
- Reversal record: the owner's decision is recorded here.

### D2 — Crosshair price label
- Untouched pre-P22 wording.

### D41 — Remove the footprint panel
- History wording that D41–D60 lock.

### D60 — The last D60 heading
- More locked history wording.

## Phase P22 — Toolbar / timezone fixes
- P22 wording.

## Phase P31 — a closed phase
- P31 wording locked in its section.

## Phase P32 — overnight band
- P32 wording locked in its section.

## Phase P33 — adversarial close-out
- P33 wording locked in its section.

## Phase P99 — a future phase
- P99 wording locked in its section.
"""


def test_p22_t5_ac1_d1_amendment_admitted_history_still_guarded(tmp_path):
    """Synthetic fixture: a D1 amendment green; a D41 reword and a D1 deletion red."""
    repo = tmp_path / "scratch"
    rel = "docs/requirements/requirements.md"
    path = repo / rel
    path.parent.mkdir(parents=True)
    path.write_text(FIXTURE_REQUIREMENTS, encoding="utf-8")
    identity = [
        "-c", "user.name=gate",
        "-c", "user.email=gate@example.invalid",
        "-c", "commit.gpgsign=false",
    ]

    def scratch_git(*args):
        proc = subprocess.run(
            ["git", *identity, *args],
            capture_output=True, text=True, cwd=str(repo),
        )
        assert proc.returncode == 0, (
            f"scratch git {' '.join(args)} failed: {proc.stderr.strip()}"
        )
        return proc.stdout

    scratch_git("init", "-q")
    scratch_git("add", "-A")
    scratch_git("commit", "-q", "-m", "base")

    def breaches(worktree_text: str) -> list[str]:
        path.write_text(worktree_text, encoding="utf-8")
        head_text = scratch_git("show", f"HEAD:{rel}")
        removed = _removed_lines(
            scratch_git("diff", "-U0", "HEAD", "--", rel), rel
        )
        return _p22_history_breaches(head_text, worktree_text, removed)

    base = FIXTURE_REQUIREMENTS

    # Case 1 (the intended green): one line inside D1 is amended. Every
    # removed old line lies inside HEAD's D1 block, D41–D60 is untouched, and
    # D1 still carries its rows, colours and criteria.
    amended = base.replace(
        "- **AC-D1.1** pre-market is orange.",
        "- **AC-D1.1** pre-market is orange (amended 2026-12-11).",
    )
    assert amended != base
    assert breaches(amended) == []

    # Case 2 (red both ways): a line inside the D41–D60 span is reworded, so
    # the span comparison and the removal attribution both name it.
    reworded = base.replace(
        "- History wording that D41–D60 lock.",
        "- History wording that D41–D60 lock, reworded.",
    )
    assert reworded != base
    found = breaches(reworded)
    assert any("D41-D60 history span was reworded" in item for item in found), found
    assert any("outside the amendable region" in item for item in found), found
    assert any(
        "History wording that D41–D60 lock." in item for item in found
    ), found

    # Case 3 (not a vacuous pass): the whole D1 block is deleted. Its removed
    # lines all lie inside the vanished HEAD span, so only the present-tree
    # D1 pin can catch this — and it does.
    lines = base.splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.startswith("### D1 ")
    )
    end = next(
        i for i, line in enumerate(lines) if i > start and line.startswith("### D2 ")
    )
    deleted = "\n".join(lines[:start] + lines[end:]) + "\n"
    found = breaches(deleted)
    assert any("`### D1` session block is missing" in item for item in found), found
    assert not any("outside the amendable region" in item for item in found), found


def _fixture_line(text: str, needle: str) -> int:
    """The 1-based line number of the first line containing ``needle``."""
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    raise AssertionError(f"no line contains {needle!r}")


@pytest.mark.parametrize(
    "needle",
    [
        "- P32 wording locked in its section.",
        "- P33 wording locked in its section.",
        "- P99 wording locked in its section.",
    ],
)
def test_a_phase_section_removal_is_admitted_by_the_amendable_region(needle):
    """A removal inside `## Phase P32`/`P33`/`P99` produces no breach.

    The region floor is a constant (32), not a list: the future P99 section is
    admitted with no edit to the helper.
    """
    removed = [(_fixture_line(FIXTURE_REQUIREMENTS, needle), needle)]
    assert _p22_history_breaches(
        FIXTURE_REQUIREMENTS, FIXTURE_REQUIREMENTS, removed
    ) == []


@pytest.mark.parametrize(
    "needle",
    [
        "- History wording that D41–D60 lock.",
        "- Untouched pre-P22 wording.",
    ],
)
def test_a_removal_outside_the_amendable_region_is_still_named(needle):
    """A D41 or D2 removal is reported with its old line number and text."""
    removed = [(_fixture_line(FIXTURE_REQUIREMENTS, needle), needle)]
    found = _p22_history_breaches(
        FIXTURE_REQUIREMENTS, FIXTURE_REQUIREMENTS, removed
    )
    assert any("outside the amendable region" in item for item in found), found
    assert any(needle in item for item in found), found


def test_a_reworded_d41_line_is_still_a_breach():
    """A reword is a removal plus an addition; the removal is named."""
    old = "- History wording that D41–D60 lock."
    new = "- History wording that D41–D60 lock, reworded."
    reworded = FIXTURE_REQUIREMENTS.replace(old, new)
    removed = [(_fixture_line(FIXTURE_REQUIREMENTS, old), old)]
    found = _p22_history_breaches(FIXTURE_REQUIREMENTS, reworded, removed)
    assert any("D41-D60 history span was reworded" in item for item in found), found
    assert any("outside the amendable region" in item for item in found), found
    assert any(old in item for item in found), found


# -- P22-T5-AC2: shared-seam record (AC-D64.2, confirmed - nothing assumed) -


def test_p22_t5_ac2_shared_seam_record():
    """DG114 confirmed one seam with axisProbe evidence; DG115/DG116 closed."""
    # DG114 - CONFIRMED: one live tz apply path closes both D62 (toggle
    # re-labels) and D64 (axis correct). The shipped seam, end to end:
    view_src = (REPO / "ui" / "lwc_view.py").read_text(encoding="utf-8")
    assert "def set_timezone" in view_src, "view set_timezone callee missing"
    assert '"op": "set_timezone"' in view_src, "tz bridge op missing"
    main_src = (REPO / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert '_chart_call("set_timezone"' in main_src, "tz fan-out call missing"
    assert '"chart/timezone"' in main_src, "QSettings tz persist key missing"
    page_src = (LWC_DIR / "chart.js").read_text(encoding="utf-8")
    assert 'op.op === "set_timezone"' in page_src, "page tz apply leg missing"
    assert "tickMarkFormatter: tickMarkFormatterFn" in page_src, (
        "tick formatter re-apply missing")
    assert "localization: { timeFormatter: timeFormatterFn }" in page_src, (
        "time formatter re-apply missing")
    # axisProbe evidence surface: the probe echoes the live tzOffset next to
    # the rendered labels.
    assert "tzOffset: tzOffset" in page_src, "axisProbe tzOffset echo missing"
    # The toggle-matrix evidence ships in the gate run: the P22-T2/T3 suites
    # exist and assert through the live probe.
    matrix = REPO / "tests" / "test_d62_d64_tick_labels.py"
    assert matrix.is_file(), "toggle-matrix suite test_d62_d64_tick_labels.py missing"
    assert "lwAxisProbe" in matrix.read_text(encoding="utf-8"), (
        "toggle-matrix suite asserts nothing through lwAxisProbe")
    toggle = REPO / "tests" / "test_d62_timezone_toggle.py"
    assert toggle.is_file(), "toggle suite test_d62_timezone_toggle.py missing"

    # DG115 - CLOSED: the vertical line stays the library Normal line. No
    # slot-snapping was found on the vertical leg, so no owner decision was
    # needed and none was assumed: mode id 0 ("normal"), both lines visible
    # with labels, and no Magnet token anywhere in the shipped interaction
    # layer.
    inter_src = (LWC_DIR / "interaction.js").read_text(encoding="utf-8")
    assert "CROSSHAIR_MODE_ID = 0" in inter_src, "crosshair mode id moved"
    assert 'CROSSHAIR_MODE_NAME = "normal"' in inter_src, "crosshair mode renamed"
    assert "Magnet" not in inter_src, (
        "Magnet token in interaction.js - DG115 assumed, not closed")

    # DG116 - CLOSED: the D61 fix stayed label-field-local. No D19/D20
    # fixture was re-baselined. The comparison is phase-relative (P30-T6):
    # paths under tests/ that differ from the phase's declared base and lie
    # outside the phase's declared tests/ footprint are breaches. An
    # uncommitted edit inside the footprint is admitted (the same verdict
    # committed or not), and untracked files never appear in `git diff`.
    base, allowlist = _phase_graph()
    base = _git("rev-parse", "--verify", f"{base}^{{commit}}").strip()
    _git("merge-base", "--is-ancestor", base, "HEAD")
    # This half is permanent: no phase may ever declare a D19/D20 fixture.
    assert allowlist.isdisjoint(D19_D20_FIXTURES), (
        "D19/D20 fixture declared in the phase footprint, DG116 not closed: "
        f"{sorted(allowlist & D19_D20_FIXTURES)}"
    )
    # Only the live phase-delta half is phase-scoped in time (Q-98): after the
    # review log closes, later authorised deltas belong to their own quick-task
    # specs, not this fence. The mechanism stays falsifiable either way
    # (test_p30_t6_dg116_phase_base_scope_fence and
    # test_the_scope_breach_mechanism_still_names_an_unlisted_file).
    if phase_is_closed(_phase_id()):
        breaches = []
    else:
        breaches = _scope_breaches(REPO, base, allowlist)
    assert not breaches, (
        f"D19/D20 fixtures re-baselined, DG116 not closed: {breaches}"
    )


# -- P30-T6: DG116's fence is phase-relative (AC-P30-06-BASE) ---------------


def test_p30_t6_dg116_phase_base_scope_fence(tmp_path):
    """An allowlisted edit is admitted committed or not; an unlisted one is named."""
    repo = tmp_path / "scratch"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "listed.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "tests" / "unlisted.py").write_text("y = 1\n", encoding="utf-8")
    identity = [
        "-c", "user.name=gate",
        "-c", "user.email=gate@example.invalid",
        "-c", "commit.gpgsign=false",
    ]

    def scratch_git(*args):
        proc = subprocess.run(
            ["git", *identity, *args],
            capture_output=True, text=True, cwd=str(repo),
        )
        assert proc.returncode == 0, (
            f"scratch git {' '.join(args)} failed: {proc.stderr.strip()}"
        )
        return proc.stdout

    scratch_git("init", "-q")
    scratch_git("add", "-A")
    scratch_git("commit", "-q", "-m", "base")
    base = scratch_git("rev-parse", "HEAD").strip()
    allowlist = frozenset({"tests/listed.py"})

    # (a) an uncommitted allowlisted edit: the defect this repair fixes.
    (repo / "tests" / "listed.py").write_text("x = 2\n", encoding="utf-8")
    assert _scope_breaches(repo, base, allowlist) == []

    # (b) the same edit committed: same verdict, not invisible.
    scratch_git("commit", "-qam", "allowlisted edit")
    assert _scope_breaches(repo, base, allowlist) == []

    # (c) a real scope breach is still reported, by name.
    (repo / "tests" / "unlisted.py").write_text("y = 2\n", encoding="utf-8")
    assert _scope_breaches(repo, base, allowlist) == ["tests/unlisted.py"]

    # The live base is the graph's own value — never HEAD — and resolves.
    graph = json.loads(GRAPH.read_text(encoding="utf-8"))
    live_base, _ = _phase_graph()
    assert live_base == graph["meta"]["baseline_commit"]
    assert _git("rev-parse", "--verify", f"{live_base}^{{commit}}").strip()
    _git("merge-base", "--is-ancestor", live_base, "HEAD")


# -- P30-T6: the allowlist is the graph's declared footprint (AC-P30-06-ALLOWLIST) --


def test_p30_t6_dg116_allowlist_derivation():
    """The allowlist is the graph-derived tests/ footprint, D19/D20 excluded."""
    graph = json.loads(GRAPH.read_text(encoding="utf-8"))
    expected = frozenset(
        path
        for task in graph["tasks"]
        for path in task.get("touches_files") or ()
        if path.startswith("tests/")
    )
    allowlist = _phase_test_allowlist()
    assert allowlist == expected, (
        f"phase allowlist drifted from the graph: {sorted(allowlist ^ expected)}"
    )
    # ESC-151: this gate is not required to edit itself. A phase that never
    # touches this file must still pass; falsifiability stays in the probe —
    # against no footprint at all, a gate edit is still named as a breach.
    assert _breaches_from_names(
        ["tests/test_d64_batch_gate.py"], frozenset()
    ) == ["tests/test_d64_batch_gate.py"]
    assert allowlist.isdisjoint(D19_D20_FIXTURES), (
        f"D19/D20 fixture in the phase footprint: "
        f"{sorted(allowlist & D19_D20_FIXTURES)}"
    )
    assert _breaches_from_names(
        ["tests/test_toolbar_d20.py"], allowlist
    ) == ["tests/test_toolbar_d20.py"]
    # Positive probe derived from the phase's own footprint (never a P30-era
    # filename): a declared path is admitted, so later phases stand.
    if allowlist:
        listed = sorted(allowlist)[0]
        assert _breaches_from_names([listed], allowlist) == []


# -- Q-98: the phase-closed predicate (the relaxation stays falsifiable) ----


def _write_review_log(root: Path, phase: str, text: str) -> Path:
    """Write ``docs/code_review/review_log_<phase>.md`` under ``root``."""
    reviews = root / "docs" / "code_review"
    reviews.mkdir(parents=True, exist_ok=True)
    path = reviews / f"review_log_{phase}.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_phase_is_open_when_the_log_ends_with_another_status(tmp_path):
    _write_review_log(
        tmp_path, "P99", "# Review\n\nDraft findings.\n\nStatus: CHANGES_REQUIRED\n"
    )
    assert phase_is_closed("P99", tmp_path) is False


def test_phase_is_open_when_the_log_is_empty(tmp_path):
    _write_review_log(tmp_path, "P99", "\n\n   \n")
    assert phase_is_closed("P99", tmp_path) is False


def test_phase_is_open_when_the_log_is_missing(tmp_path):
    assert phase_is_closed("P99", tmp_path) is False


def test_phase_is_open_when_the_marker_is_not_the_last_non_empty_line(tmp_path):
    # The marker appears, but more content follows: not a close.
    _write_review_log(
        tmp_path,
        "P99",
        "# Review\n\nStatus: REVIEW_COMPLETE\n\n"
        "Dated addendum appended after the close.\n",
    )
    assert phase_is_closed("P99", tmp_path) is False


def test_phase_is_closed_when_the_marker_is_the_last_non_empty_line(tmp_path):
    _write_review_log(
        tmp_path,
        "P99",
        "# Review\n\nBody.\n\nStatus: REVIEW_COMPLETE\n\n\n",
    )
    assert phase_is_closed("P99", tmp_path) is True


def test_the_scope_breach_mechanism_still_names_an_unlisted_file(tmp_path):
    """Closing the phase gates the live fence, never ``_scope_breaches``."""
    repo = tmp_path / "scratch"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "listed.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "tests" / "unlisted.py").write_text("y = 1\n", encoding="utf-8")
    identity = [
        "-c", "user.name=gate",
        "-c", "user.email=gate@example.invalid",
        "-c", "commit.gpgsign=false",
    ]

    def scratch_git(*args):
        proc = subprocess.run(
            ["git", *identity, *args],
            capture_output=True, text=True, cwd=str(repo),
        )
        assert proc.returncode == 0, (
            f"scratch git {' '.join(args)} failed: {proc.stderr.strip()}"
        )
        return proc.stdout

    scratch_git("init", "-q")
    scratch_git("add", "-A")
    scratch_git("commit", "-q", "-m", "base")
    base = scratch_git("rev-parse", "HEAD").strip()

    (repo / "tests" / "unlisted.py").write_text("y = 2\n", encoding="utf-8")
    assert _scope_breaches(
        repo, base, frozenset({"tests/listed.py"})
    ) == ["tests/unlisted.py"]


# -- P22-T5-AC3: green gate + guard adjudication (re-pin, never weaken) -----


def test_p22_t5_ac3_guards_adjudicated_and_page_core_green():
    """2 P21-deferred guards re-pointed at the D1 carve-out; page core green."""
    guards = {
        REPO / "tests" / "test_p20_proxy_guard.py": "test_p20_t3_ac2_history_intact",
        REPO / "tests" / "test_d60_follow_offset.py": "test_p21_t3_ac2_history_intact",
    }
    for path, node in guards.items():
        assert path.is_file(), f"guard file missing: {path.name}"
        src = path.read_text(encoding="utf-8")
        # Adjudication is re-pointed, never weakened: both guards keep a
        # non-vacuous carve-out — a -U0 diff against HEAD whose every removed
        # old line must sit inside HEAD's amendable region (the attribution
        # call). The pre-amendment empty-diff pin is gone by design; the
        # attribution call replaces it and still reddens on any outside line.
        assert '"diff", "-U0", "HEAD"' in src, f"{node} weakened: diff pin gone"
        assert "outside_amendable_removals(" in src, (
            f"{node} weakened: amendable-region attribution call gone"
        )
    # Both guards still run (collected, not skipped, not deleted).
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only",
         *[str(p) for p in guards]],
        capture_output=True, text=True, cwd=str(REPO),
    )
    assert proc.returncode == 0, f"guard collection failed: {proc.stderr[-1000:]}"
    for node in guards.values():
        assert node in proc.stdout, f"guard no longer collected: {node}"
    # P22 page leg: the zone-aware formatter core is green on node --test
    # (the offscreen half runs in this same full-suite invocation).
    target = LWC_DIR / "tz_format.test.js"
    assert target.is_file(), "P22 page formatter suite tz_format.test.js missing"
    proc = subprocess.run(
        ["node", "--test", str(target)],
        capture_output=True, text=True, cwd=str(REPO), timeout=180)
    assert proc.returncode == 0, f"tz_format node suite red: {proc.stderr[-2000:]}"
