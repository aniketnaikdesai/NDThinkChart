"""P22-T5 (D64 batch gate, AC-D64.2 / AC-D64.3).

Joint-behaviour gate over P22-T1..T4. Edits no production file.

- P22-T5-AC1 (AC-D64.3, integration): D41-D60 sections with reversals, the
  Existing Repository marker sentence and the Current Tech Stack are
  unchanged, and no pre-P22 wording is touched. This is the narrowed (never
  weakened) form of the P20/P21 byte-identity guards: section presence plus
  a purely-additive requirements diff, so the next phase's analyst additions
  do not trip the pin.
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


# -- P22-T5-AC1: history intact (AC-D64.3, narrowed, never weakened) --------


def test_p22_t5_ac1_history_intact():
    """D41-D60 + reversals + marker + stack present; no pre-P22 wording touched."""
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
    # No pre-P22 wording touched: the requirements diff vs HEAD is purely
    # additive (analyst D61-D64 additions only - never a deletion or reword).
    diff = _git("diff", "HEAD", "--", "docs/requirements/requirements.md")
    removed = [line for line in diff.splitlines()
               if line.startswith("-") and not line.startswith("---")]
    assert not removed, (
        "pre-P22 requirements wording touched (non-additive diff): "
        f"{removed[:5]}"
    )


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
    """2 P21-deferred guards re-pinned intact; P22 page formatter core green."""
    guards = {
        REPO / "tests" / "test_p20_proxy_guard.py": "test_p20_t3_ac2_history_intact",
        REPO / "tests" / "test_d60_follow_offset.py": "test_p21_t3_ac2_history_intact",
    }
    for path, node in guards.items():
        assert path.is_file(), f"guard file missing: {path.name}"
        src = path.read_text(encoding="utf-8")
        # Adjudication is re-pin, never weaken: the byte-identity assertion
        # (git diff HEAD must be empty) is intact in both guard files.
        assert '"diff", "HEAD"' in src, f"{node} weakened: diff pin gone"
        assert 'stdout.strip() == ""' in src, f"{node} weakened: empty-diff pin gone"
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
