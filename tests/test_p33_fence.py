"""P33-T18 — the phase fence for D111–D132 (``AC-D132.4``, and ``AC-D129.5``'s
record half).

One assertion per named artefact a later batch could quietly move. The fence
asserts the **invariant**, never a literal list a later phase would have to
widen (AR-P33-12, the P6 lesson): every register id carries its elements, the
audit ids are aliases only, the safety surface has no order call site, the
Existing Repository markers are byte-identical to the phase's baseline, the
``D1``–``D110`` record is untouched except D129's four named amendment lines,
the phase's companion sections and ``Status:`` marker are present, the delta
is inside the phase's declared footprint (time-scoped through
``phase_is_closed``), and the codebase map carries the P33 note with no
pending doc-sync file.

The fence reads the live record and the live tree — no commit hash, file
count or line number is copied from prose. The phase's baseline is
``docs/tasks/task-graph.json``'s ``meta.baseline_commit``; nothing here pins
``HEAD``.

**D129's named amendment.** ``AC-D129.5`` is the record half of the band-clip
change: ``D110.3`` carries the amended text in place, ``AC-D110.3`` and
``AC-D110.6`` carry it in their own lines, and the P32 Constraints' freeze
line names the load-edge clip as the one authorised exception. ``FI-P32-1``'s
text stands untouched in ``docs/plan.md`` and is superseded only for the clip
point in ``docs/architecture.md``. The ``D1``–``D110`` comparison admits
exactly those four lines and nothing else, so a later reword, deletion or a
fifth edit reddens here.

**G9–G14 are owner-run and never claimed here.** No case in this suite — and
no case in the phase's other five suites — asserts a live gate; each gate's
settling observation belongs to the owner's run and to nothing in this
build. ``test_no_p33_case_asserts_a_live_gate`` is the machine-checkable
half, and the record's *Live gates* section states it in words.

The non-regression ledger is pinned **row by row**: the 11 rows in
``requirements.md`` each name at least one ``AC-D<id>.<n>`` criterion, and
``LEDGER_PINS`` records each row's naming set. A row that loses its AC is a
blocker, named by number rather than papered over.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_d64_batch_gate import phase_is_closed

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = REPO_ROOT / "docs" / "requirements" / "requirements.md"
CODEBASE_MAP = REPO_ROOT / "docs" / "codebase-map.md"
TASK_GRAPH = REPO_ROOT / "docs" / "tasks" / "task-graph.json"
PLAN = REPO_ROOT / "docs" / "plan.md"
ARCHITECTURE = REPO_ROOT / "docs" / "architecture.md"

#: The Existing Repository marker sentence (R25's standing rule).
MARKER_SENTENCE = "This is an existing repository."

#: The phase's register ids (A265): D111–D132, the audit's D-01→D-22 order.
REGISTER_IDS = tuple(range(111, 133))

#: The six suites the phase adds (five built before this fence).
NEW_SUITES = (
    "tests/test_p33_data_path.py",
    "tests/test_p33_rt_holds.py",
    "tests/test_p33_page.py",
    "tests/test_p33_startup.py",
    "tests/test_p33_persistence.py",
    "tests/test_p33_fence.py",
)

#: The phase's companion sections (the record's structure after the waves).
COMPANION_HEADINGS = (
    "### Problem Statement (P33 slice)",
    "### Goals (P33)",
    "### Non-Goals (P33)",
    "### Constraints (P33)",
    "### Glossary (P33 additions)",
    "### Non-regression ledger (P33 — what must NOT change)",
    "### User Journeys (P33)",
    "### Acceptance Criteria (P33 — offscreen unless named as a gate)",
    "### Live gates (owner-run — G9–G14; never suite gates)",
    "### Assumptions (P33 — A265–A285)",
    "### Risks / Unknowns (P33)",
)

#: The six live gates: owner-run observations, never suite evidence.
GATES = ("G9", "G10", "G11", "G12", "G13", "G14")

#: The three order tokens the safety scan forbids in production modules.
ORDER_TOKENS = ("placeOrder", "cancelOrder", "reqGlobalCancel")

#: The production surface the order scan walks (the vendored ``.venv`` — where
#: ``ibapi`` itself defines the three calls — is deliberately not entered).
PRODUCTION_DIRS = ("ui", "services", "data", "ibkr", "config", "packaging")
PRODUCTION_FILES = ("main.py",)

#: The non-regression ledger's row-by-row naming ACs, as the record states
#: them (``requirements.md`` § *Non-regression ledger (P33 …)*). Every row
#: names a criterion; no row is allowed to lose one.
LEDGER_PINS: dict[int, frozenset[str]] = {
    1: frozenset({"AC-D120.3", "AC-D128.3"}),
    2: frozenset({"AC-D111.1", "AC-D111.4"}),
    3: frozenset({"AC-D111.3"}),
    4: frozenset({"AC-D113.4", "AC-D121.3"}),
    5: frozenset({"AC-D129.4", "AC-D129.5"}),
    6: frozenset({"AC-D117.2", "AC-D116.3"}),
    7: frozenset({"AC-D118.5", "AC-D119.3"}),
    8: frozenset({"AC-D127.3"}),
    9: frozenset({"AC-D131.3"}),
    10: frozenset({"AC-D132.4"}),
    11: frozenset({"AC-D132.4"}),
}

#: The D1–D110 lines D129's amendment may rewrite. Removed/rewritten old
#: lines and added new lines are matched by these anchors, so any other edit
#: to the pre-P33 record is a named breach.
_AMENDMENT_REMOVED = (
    r"^- \*\*The existing two bands are frozen\.\*\*",
    r"^- \*\*AC-D110\.3 \(the midnight-crossing and clipped edges\)\*\*",
    r"^- \*\*AC-D110\.6 \(pre/post frozen; their tests updated, not weakened\)\*\*",
)
_AMENDMENT_ADDED = (
    r"^  - \*\*\[AMENDED 2026-12-11 — P33/D129\]\*\*",
    r"^- \*\*The existing two bands are frozen\.\*\*",
    r"^- \*\*AC-D110\.3 \(the midnight-crossing and clipped edges\)\*\*",
    r"^- \*\*AC-D110\.6 \(pre/post frozen; their tests updated, not weakened\)\*\*",
)

#: Any ``G9``–``G14`` token inside a case's assert (or its name) is a claim.
_GATE_TOKEN = re.compile(r"\bG(?:9|1[0-4])\b")


# ── helpers ────────────────────────────────────────────────────────────────

def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _git(*args: str) -> str:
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
    return completed.stdout


def _baseline_requirements() -> str:
    graph = json.loads(_text(TASK_GRAPH))
    baseline = str((graph.get("meta") or {}).get("baseline_commit") or "").strip()
    assert baseline, "docs/tasks/task-graph.json has no meta.baseline_commit"
    return _git("show", f"{baseline}:docs/requirements/requirements.md")


def _phase_meta() -> dict:
    return json.loads(_text(TASK_GRAPH)).get("meta") or {}


def _phase_section(text: str) -> str:
    """The ``## Phase P33`` section, up to the next phase heading (or EOF)."""
    start = text.index("## Phase P33")
    later = re.search(r"(?m)^## Phase P", text[start + 1:])
    end = start + 1 + later.start() if later else len(text)
    return text[start:end]


def _defect_sections(section: str) -> dict[int, str]:
    """``{register id: entry body}`` for every ``#### D<id> —`` entry."""
    entries = list(re.finditer(r"(?m)^#### D(\d+) — ", section))
    bodies: dict[int, str] = {}
    for index, match in enumerate(entries):
        tail = section[match.end():]
        ends = [len(section)]
        nxt = re.search(r"(?m)^#### D\d+ — ", tail)
        if nxt:
            ends.append(match.end() + nxt.start())
        wave = re.search(r"(?m)^### ", tail)
        if wave:
            ends.append(match.end() + wave.start())
        bodies[int(match.group(1))] = section[match.start():min(ends)]
    return bodies


def _acceptance_ledger(section: str) -> str:
    start = section.index("### Acceptance Criteria (P33")
    end = section.index("### Live gates (owner-run")
    return section[start:end]


def _ledger_section(section: str) -> str:
    start = section.index("### Non-regression ledger (P33")
    end = section.index("### Wave P33-1")
    return section[start:end]


def _marker_line(text: str) -> str:
    for line in text.splitlines():
        if line.startswith(MARKER_SENTENCE):
            return line
    raise AssertionError("the Existing Repository marker sentence is not a line start")


def _tech_stack_block(text: str) -> str:
    lines = text.splitlines()
    start = next(
        index
        for index, line in enumerate(lines)
        if line.startswith("**Current Tech Stack:**")
    )
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if lines[index].startswith("## ")
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


def _d1_to_d110_region(text: str, end_marker: str | None = None) -> list[str]:
    """The defect record from ``### D1`` to the P33 heading (trailing blanks cut)."""
    lines = text.splitlines()
    start = next(
        index for index, line in enumerate(lines) if re.match(r"^### D1\b", line)
    )
    end = len(lines)
    if end_marker is not None:
        end = next(
            index for index, line in enumerate(lines) if line.startswith(end_marker)
        )
    region = lines[start:end]
    while region and not region[-1].strip():
        region.pop()
    return region


def _phase_allowlist() -> frozenset[str]:
    """Every path the P33 graph's tasks declare, plus the ``docs/`` record."""
    tasks = json.loads(_text(TASK_GRAPH)).get("tasks") or ()
    if isinstance(tasks, dict):
        tasks = tasks.values()
    return frozenset(
        path
        for task in tasks
        if isinstance(task, dict)
        for path in task.get("touches_files") or ()
    )


def _tree_scope() -> set[str]:
    baseline = str(_phase_meta()["baseline_commit"])
    changed = {
        line
        for line in _git("diff", "--name-only", baseline).splitlines()
        if line
    }
    untracked = {
        line
        for line in _git("ls-files", "--others", "--exclude-standard").splitlines()
        if line
    }
    return changed | untracked


def _ledger_rows(section: str) -> dict[int, set[str]]:
    """``{row number: named AC ids}`` for the non-regression ledger table."""
    rows: dict[int, set[str]] = {}
    for line in _ledger_section(section).splitlines():
        match = re.match(r"^\|\s*(\d+)\s*\|", line)
        if not match:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows[int(match.group(1))] = set(re.findall(r"AC-D\d+\.\d+", cells[-1]))
    return rows


# ── AC-D132.4 / P33-T18-01 — the register's structure ──────────────────────

def test_the_p33_register_carries_every_id_and_its_elements():
    """Each D111–D132 entry: id, severity, mechanism, expected behaviour, AC."""
    section = _phase_section(_text(REQUIREMENTS))
    entries = _defect_sections(section)
    assert set(entries) == set(REGISTER_IDS), (
        "P33's register ids moved: "
        f"missing={sorted(set(REGISTER_IDS) - set(entries))} "
        f"extra={sorted(set(entries) - set(REGISTER_IDS))}"
    )

    problems: list[str] = []
    for ident in REGISTER_IDS:
        body = entries[ident]
        if not re.search(r"\*\*Severity:\*\*\s*(?:HIGH|MEDIUM|LOW)\b", body):
            problems.append(f"D{ident}: no severity (HIGH/MEDIUM/LOW)")
        if "**Observed in code" not in body:
            problems.append(f"D{ident}: no mechanism ('**Observed in code …')")
        if "**Expected behaviour" not in body:
            problems.append(f"D{ident}: no expected-behaviour field")
        if not re.search(rf"AC-D{ident}\.\d+", body):
            problems.append(f"D{ident}: names no AC-D{ident}.<n> criterion")
    assert not problems, "P33 entries lost an element:\n" + "\n".join(problems)


def test_every_register_id_has_a_criterion_and_the_amendment_criterion_is_present():
    """The phase ledger owns every id, and AC-D129.5's record arm is live."""
    ledger = _acceptance_ledger(_phase_section(_text(REQUIREMENTS)))
    found = {(int(ident), int(suffix)) for ident, suffix in re.findall(
        r"\*\*AC-D(\d+)\.(\d+)", ledger
    )}
    families = {ident for ident, _ in found}
    assert families == set(REGISTER_IDS), (
        "the phase's criterion ledger moved: "
        f"missing={sorted(set(REGISTER_IDS) - families)} "
        f"extra={sorted(families - set(REGISTER_IDS))}"
    )
    assert (129, 5) in found, "AC-D129.5 (the record moves) is missing"


def test_the_audit_ids_appear_only_as_aliases():
    """No criterion or heading is named after an audit id (A265)."""
    text = _text(REQUIREMENTS)
    section = _phase_section(text)
    assert not re.search(r"AC-D-\d", text), "a criterion is named after an audit id"
    assert not re.search(r"(?m)^#{2,6} .*\bD-\d{2}\b", section), (
        "a heading is named after an audit id"
    )

    # Every D-xx occurrence sits in an alias slot: the ledger's audit column,
    # an entry's '**Audit finding:**' line, or the attribution's alias note.
    for match in re.finditer(r"D-\d{2}", section):
        line_start = section.rfind("\n", 0, match.start()) + 1
        line_end = section.find("\n", match.end())
        line = section[line_start:line_end]
        assert (
            line.lstrip().startswith("| D")
            or "**Audit finding:**" in line
            or "D-01…D-22" in line
            or "D-01→D-22" in line
        ), f"audit id used outside an alias slot: {line[:160]!r}"

    # Each entry aliases exactly one audit id, and the ledger maps all 22.
    for ident in REGISTER_IDS:
        body = _defect_sections(section)[ident]
        assert re.search(r"\*\*Audit finding:\*\* D-\d{2}", body), (
            f"D{ident} has no '**Audit finding:** D-xx' alias"
        )
    rows = [
        line
        for line in section.splitlines()
        if re.match(r"^\| D\d+ \| D-\d{2} \|", line)
    ]
    assert len(rows) == len(REGISTER_IDS), (
        f"the verification ledger has {len(rows)} register→alias rows, "
        f"expected {len(REGISTER_IDS)}"
    )
    register = [int(re.match(r"^\| D(\d+) ", line).group(1)) for line in rows]
    aliases = [re.search(r"\| (D-\d{2}) \|", line).group(1) for line in rows]
    assert sorted(register) == list(REGISTER_IDS)
    assert len(set(aliases)) == len(REGISTER_IDS), "two register ids share an alias"


def test_the_companion_sections_and_standalone_status_markers_are_present():
    """The phase's own sections and every phase's machine-readable marker."""
    text = _text(REQUIREMENTS)
    section = _phase_section(text)
    for heading in COMPANION_HEADINGS:
        assert heading in section, f"P33 lost its companion section: {heading!r}"
    for journey in range(95, 100):
        assert f"#### Journey {journey} —" in section, f"Journey {journey} missing"
    assert re.search(r"(?m)^Status:", section), "P33 lost its standalone Status: marker"

    lines = text.splitlines()
    starts = [
        (index, int(match.group(1)))
        for index, line in enumerate(lines)
        for match in [re.match(r"^## Phase P(\d+)\b", line)]
        if match
    ]
    for position, (start, number) in enumerate(starts):
        end = (
            starts[position + 1][0]
            if position + 1 < len(starts)
            else len(lines)
        )
        body = "\n".join(lines[start:end])
        assert re.search(r"(?m)^Status:", body), (
            f"## Phase P{number} lost its standalone Status: marker"
        )


# ── AC-D132.4 / P33-T18-02 — the record and the safety surface ─────────────

def test_the_marker_sentence_and_current_tech_stack_match_the_baseline_bytes():
    """The marker line and the Current Tech Stack block, byte-for-byte."""
    base = _baseline_requirements()
    tree = _text(REQUIREMENTS)

    assert _marker_line(tree) == _marker_line(base), (
        "the Existing Repository marker line moved away from the baseline"
    )
    assert _tech_stack_block(tree) == _tech_stack_block(base), (
        "the Current Tech Stack block is not byte-identical to the baseline"
    )
    assert _tech_stack_block(tree).strip()


def test_no_production_order_call_site_exists():
    """No production module calls placeOrder/cancelOrder/reqGlobalCancel."""
    hits: list[str] = []
    targets = [REPO_ROOT / name for name in PRODUCTION_DIRS]
    targets.extend(REPO_ROOT / name for name in PRODUCTION_FILES)
    for target in targets:
        files = [target] if target.is_file() else sorted(target.rglob("*.py"))
        for path in files:
            if not path.is_file():
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
            relativity = path.relative_to(REPO_ROOT)
            for token in ORDER_TOKENS:
                if token in source:
                    hits.append(f"{relativity}: {token}")
    assert not hits, f"a production order call site exists: {hits}"


def test_d1_to_d110_are_unchanged_except_the_named_d129_amendment():
    """The pre-phase record, modulo exactly D129's four amendment lines."""
    base = _baseline_requirements()
    tree = _text(REQUIREMENTS)
    base_region = _d1_to_d110_region(base)
    tree_region = _d1_to_d110_region(tree, end_marker="## Phase P33")

    matcher = difflib.SequenceMatcher(None, base_region, tree_region, autojunk=False)
    breaches: list[str] = []
    for tag, start, stop, new_start, new_stop in matcher.get_opcodes():
        if tag == "equal":
            continue
        for line in base_region[start:stop]:
            if not any(re.match(pattern, line) for pattern in _AMENDMENT_REMOVED):
                breaches.append(f"removed/rewritten outside D129's record: {line[:140]!r}")
        for line in tree_region[new_start:new_stop]:
            if not any(re.match(pattern, line) for pattern in _AMENDMENT_ADDED):
                breaches.append(f"added outside D129's record: {line[:140]!r}")
                continue
            if (
                "AC-D110.3" in line
                or "AC-D110.6" in line
                or "existing two bands" in line
            ):
                assert "P33/D129" in line, (
                    f"D129's amendment line does not name itself: {line[:140]!r}"
                )
    assert not breaches, "D1–D110 changed beyond D129's named amendment:\n" + "\n".join(
        breaches
    )


def test_the_d129_amendment_is_carried_in_place_and_fi_p32_1_stands():
    """AC-D129.5's record half: D110.3, AC-D110.3, the freeze line, FI-P32-1."""
    text = _text(REQUIREMENTS)
    amended_bullet = "  - **[AMENDED 2026-12-11 — P33/D129]**"
    assert amended_bullet in text, "the D110.3 amendment bullet is missing"

    # D110.3 itself carries the bullet in place (before D110.4).
    d110_3 = text.index("**D110.3 — every existing emission rule is preserved")
    d110_4 = text.index("**D110.4 — every bar stays visible and cached")
    amendment = text.index(amended_bullet)
    assert d110_3 < amendment < d110_4, (
        "the amendment bullet is not carried inside D110.3"
    )
    assert "t_max + bar_period" in text[d110_3:d110_4]

    # AC-D110.3 and AC-D110.6 carry the amended scope in their own lines.
    ac_110_3 = next(
        line
        for line in text.splitlines()
        if line.startswith("- **AC-D110.3 (the midnight-crossing and clipped edges)**")
    )
    assert "t_max + bar_period" in ac_110_3 and "P33/D129" in ac_110_3
    ac_110_6 = next(
        line
        for line in text.splitlines()
        if line.startswith(
            "- **AC-D110.6 (pre/post frozen; their tests updated, not weakened)**"
        )
    )
    assert "not** the load-edge clip" in ac_110_6 or "not the load-edge clip" in ac_110_6
    assert "P33/D129" in ac_110_6

    # The P32 Constraints' freeze line names the one authorised exception.
    freeze = next(
        line
        for line in text.splitlines()
        if line.startswith("- **The existing two bands are frozen.**")
    )
    assert "load-edge clip" in freeze and "P33/D129" in freeze
    p32_start = text.index("## Phase P32")
    assert text.index(freeze) > p32_start, "the freeze line moved out of P32"

    # FI-P32-1's text stands where it was written, and the supersession is
    # recorded only for the clip point.
    plan = _text(PLAN)
    assert "FI-P32-1" in plan, "FI-P32-1's text is gone from the plan"
    assert re.search(r"FI-P32-1[^\n]*\n(?:[^\n]*\n){0,3}[^\n]*non-blocking", plan), (
        "FI-P32-1's 'non-blocking' reading is gone"
    )
    architecture = _text(ARCHITECTURE)
    assert re.search(r"`FI-P32-1` is superseded for the clip point only", architecture), (
        "architecture.md no longer records the clip-point-only supersession"
    )


# ── AC-D132.4 / AC-D129.5 / P33-T18-03 — the delta record ──────────────────

def test_the_phase_delta_is_inside_the_declared_allowlist():
    """The fixed-baseline diff, checked while P33 is open (Q-98 time scope)."""
    meta = _phase_meta()
    phase = str(meta.get("phase") or "")
    if phase != "P33":
        pytest.skip(f"P33 delta record is phase-scoped; task graph phase is {phase!r}")
    if phase_is_closed("P33"):
        pytest.skip(
            "P33 is closed: docs/code_review/review_log_P33.md ends with "
            "'Status: REVIEW_COMPLETE'. The phase delta is a fixed record and "
            "later authorised deltas are governed by their own quick-task "
            "specs, not by this fence; every presence pin stays live."
        )
    if shutil.which("git") is None:  # pragma: no cover - environment guard
        pytest.skip("git not available")

    allowlist = _phase_allowlist()
    scope = _tree_scope()

    breaches = sorted(
        path
        for path in scope
        if path not in allowlist and not path.startswith("docs/")
    )
    assert not breaches, f"P33 scope breach (outside the declared footprint): {breaches}"

    # The record itself is part of the delta, and the graph declares the six
    # suites (an under-declared phase reddens here, not at review time).
    assert "docs/requirements/requirements.md" in scope
    for suite in NEW_SUITES:
        assert suite in allowlist, f"the P33 graph does not declare {suite}"


def test_the_six_new_suites_exist_on_disk():
    missing = [rel for rel in NEW_SUITES if not (REPO_ROOT / rel).is_file()]
    assert not missing, f"P33 suites missing from the tree: {missing}"


def test_the_non_regression_ledger_rows_are_pinned_row_by_row():
    """All 11 rows, each naming its ACs; a row without one is a blocker."""
    section = _phase_section(_text(REQUIREMENTS))
    rows = _ledger_rows(section)
    assert sorted(rows) == list(range(1, 12)), (
        f"the P33 ledger's row numbers moved: {sorted(rows)}"
    )

    unnamed = sorted(number for number, named in rows.items() if not named)
    assert not unnamed, (
        "the non-regression ledger has row(s) that name no AC — a row without "
        f"a naming AC is a blocker: {unnamed}"
    )

    for number, expected in sorted(LEDGER_PINS.items()):
        missing = sorted(expected - rows[number])
        assert not missing, f"ledger row {number} lost its pin(s): {missing}"

    # Every criterion named by the ledger is a criterion the phase carries.
    ledger = _acceptance_ledger(section)
    ledger_ids = set().union(*rows.values())
    for ident in sorted(ledger_ids):
        assert f"**{ident}" in ledger, (
            f"the ledger names {ident}, which the phase criterion ledger lacks"
        )


def test_the_map_carries_the_p33_note_and_pending_doc_sync_is_absent():
    """The map's P33 note (read-only), and no un-folded doc-sync entry."""
    text = _text(CODEBASE_MAP)
    start = text.index("P33 note (2026-12-12)")
    end = text.index("<!-- MAP-SKELETON:BEGIN -->")
    note = text[start:end]
    flat = " ".join(note.split())

    for rel in NEW_SUITES:
        name = rel.rsplit("/", 1)[-1]
        assert rel in note or name in note, f"the P33 map note omits {rel}"

    assert "no new production module" in flat
    assert "one new table" in flat and "app_meta" in flat
    assert "one new op kind" in flat and "price_pin" in flat
    assert "owner-run and not claimed" in flat
    assert f"{GATES[0]}–{GATES[-1]}" in flat, "the map note omits the live-gate range"

    # A refresh appends, never replaces; the skeleton's root row stays
    # slash-free (the map lint's standing rule).
    for marker in ("P6 note", "P25 note", "P30 note", "P31 note", "P32 note"):
        assert marker in text, f"prior map annotation lost: {marker}"
    assert "(root)/" not in text

    assert not (REPO_ROOT / "docs" / "pending_doc_sync.md").exists(), (
        "docs/pending_doc_sync.md exists: a doc-sync entry was left un-folded"
    )


def test_the_live_gates_are_named_and_the_record_claims_none():
    """G9–G14 are recorded as owner-run observations, never suite evidence."""
    section = _phase_section(_text(REQUIREMENTS))
    start = section.index("### Live gates (owner-run")
    end = section.index("### Assumptions (P33")
    gates = section[start:end]
    for gate in GATES:
        assert f"**{gate} " in gates or f"**{gate}(" in gates, (
            f"the live-gates section no longer names {gate}"
        )
    assert "owner-run" in gates
    assert "never suite gates" in gates
    # The phase states the no-claim once, in words (Wave P33-6) — an owner
    # observation is never suite evidence.
    assert "No test asserts any gate" in section
    assert "no gate may be cited as suite evidence" in section
    assert f"{GATES[0]}–{GATES[-1]}" in section


def test_no_p33_case_asserts_a_live_gate():
    """AST scan: no P33 case is named after a gate or asserts one."""
    problems: list[str] = []
    for rel in NEW_SUITES:
        path = REPO_ROOT / rel
        if not path.is_file():
            problems.append(f"{rel}: missing")
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not node.name.startswith("test_"):
                continue
            if _GATE_TOKEN.search(node.name):
                problems.append(f"{rel}::{node.name}: named after a live gate")
            for child in ast.walk(node):
                if not isinstance(child, ast.Assert):
                    continue
                segment = ast.get_source_segment(source, child) or ""
                if _GATE_TOKEN.search(segment):
                    problems.append(
                        f"{rel}::{node.name}: asserts a live gate: "
                        f"{' '.join(segment.split())[:160]}"
                    )
    assert not problems, "a P33 case claims a live gate:\n" + "\n".join(problems)
