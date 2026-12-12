"""Falsifiability suite for the one shared D1 boundary (P32-T5).

``tests/d1_span.py`` is the only definition of the ``### D1 …`` block boundary
and of the D1-elided span rule. These cases prove that the definition is not
vacuous:

* the elision drops exactly the D1 heading through the line before the next
  heading, and a reword inside D1 does not move the elided-span digest;
* a reword inside D2 does move it, and a deleted D1 heading elides nothing, so
  the digest differs from the pin instead of passing vacuously;
* a ``-U0`` removal inside HEAD's amendable region — the D1 block or any
  ``## Phase P<n>`` section with ``n >= 32`` — is attributed and ignored, one
  in D2 or D41 is reported with its old line number, and with no D1 block
  every removal is reported;
* the three pin-comment blocks name the 2026-12-10 D110 decision and the
  elision rule while keeping the P28/P30 pin-trail tokens, and the repin gate
  anchors the ``elide_d1`` call (a fence that loses it reddens the gate);
* an AST/import scan proves no other module defines a heading-span or
  D1-boundary helper, and every consumer imports it from ``d1_span``.
"""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

import pytest

from d1_span import (
    AMENDABLE_PHASE_FLOOR,
    amendable_line_numbers,
    d1_block,
    elide_d1,
    outside_amendable_removals,
    removed_old_lines,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS = REPO_ROOT / "tests"
REQUIREMENTS = REPO_ROOT / "docs" / "requirements" / "requirements.md"
P14 = TESTS / "test_p14_cache_guard.py"
P15 = TESTS / "test_p15_surfacing.py"

REL = "docs/requirements/requirements.md"
MARKER = "This is an existing repository."

#: Synthetic requirements text carrying ``### D1``, ``### D2``, ``### D41``,
#: ``### D53`` and the ``## Phase P31/P32/P33/P99`` sections. Line 1-based:
#: D1 heading 4, body 5-7, D2 heading 8, D41 heading 11, D53 heading 14.
SYNTHETIC = (
    "# Requirements\n"
    "This is an existing repository. NDThinkChart is a test fixture.\n"
    "\n"
    "### D1 — Sessions\n"
    "- Pre `[04:00, 09:30)`\n"
    "- Overnight `#a1a1aa`\n"
    "\n"
    "### D2 — Crosshair\n"
    "- decimals\n"
    "\n"
    "### D41 — History\n"
    "- D41 history locked\n"
    "\n"
    "### D53 — Guard\n"
    "- protected\n"
    "\n"
    "## Phase P31 — a closed phase\n"
    "- P31 line\n"
    "\n"
    "## Phase P32 — overnight band\n"
    "- P32 amendable line\n"
    "\n"
    "## Phase P33 — adversarial close-out\n"
    "- P33 amendable line\n"
    "\n"
    "## Phase P99 — a future phase\n"
    "- P99 future line\n"
)


def _line_of(text: str, needle: str) -> int:
    """The 1-based line number of the first line containing ``needle``."""
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    raise AssertionError(f"no line contains {needle!r}")


def _span_digest(text: str) -> str:
    """sha256 of the marker-to-``### D53`` span with the D1 block elided."""
    elided = elide_d1(text)
    start = elided.index(MARKER)
    span = elided[start : elided.index("\n### D53 ")]
    return hashlib.sha256(span.encode()).hexdigest()


SYNTHETIC_PIN = _span_digest(SYNTHETIC)


def _diff(*hunks: tuple[int, str]) -> str:
    """A minimal one-file ``-U0`` diff removing one line per ``(old, text)``."""
    parts = [
        f"diff --git a/{REL} b/{REL}",
        "index 1111111..2222222 100644",
        f"--- a/{REL}",
        f"+++ b/{REL}",
    ]
    for old_line, content in hunks:
        parts.append(f"@@ -{old_line},1 +{old_line},1 @@")
        parts.append("-" + content)
    return "\n".join(parts) + "\n"


def _pin_from(path: Path) -> str:
    match = re.search(
        r'PROTECTED_SPAN_SHA256 = \(\s*"([0-9a-f]{64})"\s*\)',
        path.read_text(encoding="utf-8"),
    )
    assert match, f"{path.name}: no PROTECTED_SPAN_SHA256 literal"
    return match.group(1)


def _live_pin() -> str:
    return _pin_from(P14)


def _function_source(text: str, name: str) -> str:
    marker = f"def {name}("
    body = text[text.index(marker):]
    nxt = body.find("\ndef ", 1)
    return body[:nxt] if nxt != -1 else body


def _comment_block_above(path: Path, anchor: str) -> str:
    text = path.read_text(encoding="utf-8")
    idx = text.index(anchor)
    block: list[str] = []
    for line in reversed(text[:idx].splitlines()):
        stripped = line.strip()
        if stripped.startswith("#"):
            block.append(line)
        elif not stripped and block:
            break
        elif not stripped:
            continue
        else:
            break
    return "\n".join(reversed(block))


def _gate_anchors() -> tuple[str, ...]:
    tree = ast.parse(P14.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if node.name != "test_p28_t14_repin_is_pin_only":
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Tuple):
                targets = [
                    target.id
                    for target in sub.targets
                    if isinstance(target, ast.Name)
                ]
                if "anchors" in targets:
                    value = ast.literal_eval(sub.value)
                    return tuple(value)
    raise AssertionError("test_p28_t14_repin_is_pin_only has no anchors tuple")


def _module_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _imported_from(path: Path, module: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            names.update(alias.name for alias in node.names)
    return names


# ── P32-T5-02 — the elision and the digest, on synthetic text ──────────────


def test_elision_drops_exactly_the_d1_block():
    block = d1_block(SYNTHETIC)
    assert block is not None
    assert block["title"].startswith("D1 — Sessions")
    lines = SYNTHETIC.splitlines()
    expected = "\n".join(
        lines[: block["start"] - 1] + lines[block["end"]:]
    ) + "\n"
    assert elide_d1(SYNTHETIC) == expected
    assert "### D1 — Sessions" not in expected
    assert "### D2 — Crosshair" in expected


def test_a_reword_inside_d1_does_not_move_the_elided_digest():
    mutated = SYNTHETIC.replace(
        "- Overnight `#a1a1aa`", "- Overnight (reworded inside D1)"
    )
    assert elide_d1(mutated) == elide_d1(SYNTHETIC)
    assert _span_digest(mutated) == SYNTHETIC_PIN


def test_a_reword_inside_d2_changes_the_elided_digest():
    mutated = SYNTHETIC.replace("- decimals", "- reworded decimals")
    assert _span_digest(mutated) != SYNTHETIC_PIN
    assert _span_digest(mutated) != _live_pin()


def test_deleting_the_d1_heading_elides_nothing_and_reddens():
    mutated = SYNTHETIC.replace("### D1 — Sessions\n", "")
    assert d1_block(mutated) is None
    assert elide_d1(mutated) == mutated
    assert _span_digest(mutated) != SYNTHETIC_PIN
    assert _span_digest(mutated) != _live_pin()


def test_the_p32_d1_amendment_heading_is_never_the_session_block():
    amended = SYNTHETIC + "\n### D1 amendment (P32 — the authority being changed)\n- note\n"
    block = d1_block(amended)
    assert block is not None
    assert block["title"].startswith("D1 — Sessions")
    assert d1_block("### D1 amendment (P32)\n- only the amendment\n") is None


def test_the_three_sites_carry_one_identical_recorded_digest():
    pin = _live_pin()
    assert _pin_from(P15) == pin
    text = REQUIREMENTS.read_text(encoding="utf-8")
    assert _span_digest(text) == pin, (
        "the recorded pin is not the live D1-elided span digest"
    )


# ── P32-T5-05 / P33-T19 — removals attributed to the amendable region ─────


def test_the_region_floor_is_a_named_constant():
    """The phase floor is a constant (32), never a literal phase list."""
    assert AMENDABLE_PHASE_FLOOR == 32
    assert amendable_line_numbers(SYNTHETIC) is not None


def test_a_removal_inside_head_d1_is_attributed_and_ignored():
    diff = _diff((6, "- Overnight `#a1a1aa`"))
    assert removed_old_lines(diff, REL) == [(6, "- Overnight `#a1a1aa`")]
    assert outside_amendable_removals(SYNTHETIC, diff, REL) == []


def test_a_removal_inside_d2_is_reported_with_its_old_line_number():
    diff = _diff((9, "- decimals"))
    assert outside_amendable_removals(SYNTHETIC, diff, REL) == [(9, "- decimals")]


@pytest.mark.parametrize(
    "needle",
    [
        "- P32 amendable line",
        "- P33 amendable line",
        "- P99 future line",
    ],
)
def test_a_removal_inside_a_phase_section_is_admitted(needle):
    """P32/P33 removals are admitted; the future P99 needs no helper edit."""
    line = _line_of(SYNTHETIC, needle)
    diff = _diff((line, needle))
    assert outside_amendable_removals(SYNTHETIC, diff, REL) == []


@pytest.mark.parametrize(
    "needle",
    ["- D41 history locked", "- decimals"],
)
def test_a_removal_outside_the_amendable_region_is_reported(needle):
    line = _line_of(SYNTHETIC, needle)
    diff = _diff((line, needle))
    assert outside_amendable_removals(SYNTHETIC, diff, REL) == [(line, needle)]


def test_with_no_d1_block_every_removal_is_reported():
    head = SYNTHETIC.replace("### D1 — Sessions\n", "")
    d1_line = _line_of(SYNTHETIC, "- Overnight `#a1a1aa`")
    p32_line = _line_of(SYNTHETIC, "- P32 amendable line")
    diff = _diff(
        (d1_line, "- Overnight `#a1a1aa`"),
        (p32_line, "- P32 amendable line"),
    )
    result = outside_amendable_removals(head, diff, REL)
    assert [number for number, _ in result] == [d1_line, p32_line]


# ── P32-T5-03 — the pin comments and the repin gate ───────────────────────


def test_the_three_pin_comment_blocks_name_the_decision_and_keep_the_trail():
    sites = (
        (P14, "PROTECTED_SPAN_SHA256 = ("),
        (P15, "PROTECTED_SPAN_SHA256 = ("),
        (P14, 'expected = (\n        "6d53894'),
    )
    tokens = (
        "2026-12-10",
        "D110",
        "overnight",
        "elid",
        "4de9f5642c",
        "preamble sentence",
        "byte-identical",
    )
    for path, anchor in sites:
        comment = _comment_block_above(path, anchor)
        lowered = comment.lower()
        for token in tokens:
            assert token.lower() in lowered, (
                f"{path.name} comment above {anchor!r} omits {token!r}"
            )


def test_the_repin_gate_anchors_the_elision_call_and_bans_relaxation():
    gate = _function_source(
        P14.read_text(encoding="utf-8"), "test_p28_t14_repin_is_pin_only"
    )
    assert '"elided = elide_d1(text)"' in gate
    assert '"in span"' in gate
    assert '"startswith(PROTECTED_SPAN_SHA256)"' in gate
    assert "elided = elide_d1(text)" in _gate_anchors()


def test_a_fence_losing_its_elision_call_would_red_the_repin_gate():
    anchors = _gate_anchors()
    for name, func in (
        ("test_p14_cache_guard.py", "test_t34_history_markers_intact"),
        ("test_p15_surfacing.py", "test_t33_history_markers_intact"),
    ):
        body = _function_source((TESTS / name).read_text(encoding="utf-8"), func)
        assert "elided = elide_d1(text)" in body, f"{name} has no elision call"
        mutated = body.replace("elided = elide_d1(text)", "", 1)
        assert any(anchor not in mutated for anchor in anchors), (
            f"{name}: losing the elision call would not red the repin gate"
        )


# ── P32-T5-10 — one definition, imported by every consumer ────────────────


def test_only_d1_span_defines_the_boundary_helpers():
    helpers = {
        "heading_blocks",
        "_heading_blocks",
        "d1_block",
        "_d1_block",
        "elide_d1",
        "removed_old_lines",
        "amendable_line_numbers",
        "outside_amendable_removals",
        "outside_d1_removals",
    }
    found: dict[str, list[str]] = {}
    for path in sorted(TESTS.glob("*.py")):
        hits = _module_functions(path) & helpers
        if hits:
            found[path.name] = sorted(hits)
    assert found == {
        "d1_span.py": sorted(
            {
                "heading_blocks",
                "d1_block",
                "elide_d1",
                "removed_old_lines",
                "amendable_line_numbers",
                "outside_amendable_removals",
            }
        )
    }, f"boundary helpers defined outside tests/d1_span.py: {found}"


def test_every_consumer_imports_the_boundary_from_d1_span():
    consumers = {
        "test_d64_batch_gate.py": {
            "amendable_line_numbers",
            "d1_block",
            "removed_old_lines",
        },
        "test_p32_fence.py": {"d1_block"},
        "test_p14_cache_guard.py": {"elide_d1"},
        "test_p15_surfacing.py": {"elide_d1"},
        "test_d60_follow_offset.py": {"d1_block", "outside_amendable_removals"},
        "test_p20_proxy_guard.py": {"d1_block", "outside_amendable_removals"},
    }
    for name, required in consumers.items():
        imported = _imported_from(TESTS / name, "d1_span")
        missing = sorted(required - imported)
        assert not missing, f"{name} does not import {missing} from d1_span"
