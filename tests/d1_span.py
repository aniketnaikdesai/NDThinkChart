"""The single owner of the ``### D1 …`` block boundary and the amendable region.

Five history gates and two earlier fence sites need the same answers:

* where a markdown heading's body starts and ends (derived from the heading
  levels themselves, never from hardcoded line numbers),
* which of the headings is the ``### D1 …`` session decision block — never the
  P32 record's ``### D1 amendment …`` section, and
* which lines a later phase may amend in place: the D1 block plus every
  ``## Phase P<n> …`` section with ``n >= AMENDABLE_PHASE_FLOOR`` (32).

Keeping one definition here means the gates cannot drift apart: a change to
the boundary rule lands in one place and every consumer sees it. Consumers
import from this module; no other module defines a heading-span or D1-boundary
helper.

The elision rule (``elide_d1``): remove exactly the D1 heading line through
the line before the next heading (at the same or a shallower level), and
return the text unchanged when no D1 block exists. So a deleted D1 heading
leaves the body in the span and reddens the digest; a deleted D1 block
reproduces the pinned elided digest and is caught instead by the working-tree
D1 presence pin.
"""

from __future__ import annotations

import re


def heading_blocks(text: str) -> list[dict]:
    """Every heading and its body; spans derived from the headings, never line numbers.

    ``start`` is the 1-based number of the heading line; ``end`` is the
    0-based exclusive index of the next heading at the same or a shallower
    level (``len(lines)`` at EOF). ``text`` is the block's own body, joined
    with ``\\n`` and carrying no trailing newline.
    """
    lines = text.splitlines()
    heads: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = re.match(r"^(#{1,6}) (.*)$", line)
        if match:
            heads.append((index, len(match.group(1)), match.group(2)))
    blocks: list[dict] = []
    for position, (index, level, title) in enumerate(heads):
        end = len(lines)
        for next_index, next_level, _ in heads[position + 1:]:
            if next_level <= level:
                end = next_index
                break
        blocks.append({
            "title": title,
            "start": index + 1,  # 1-based first line
            "end": end,  # 0-based exclusive index
            "text": "\n".join(lines[index:end]),
        })
    return blocks


def d1_block(text: str) -> dict | None:
    """The ``### D1 …`` session block — never P32's ``### D1 amendment …`` section."""
    for block in heading_blocks(text):
        if not re.match(r"^D1\b", block["title"]):
            continue
        if re.match(r"^D1\s+amendment\b", block["title"], re.IGNORECASE):
            continue
        return block
    return None


def elide_d1(text: str) -> str:
    """``text`` with the ``### D1 …`` block removed (unchanged when there is none)."""
    block = d1_block(text)
    if block is None:
        return text
    lines = text.splitlines()
    remaining = lines[: block["start"] - 1] + lines[block["end"]:]
    elided = "\n".join(remaining)
    if text.endswith("\n"):
        elided += "\n"
    return elided


def removed_old_lines(diff_text: str, rel: str) -> list[tuple[int, str]]:
    """``(old line number, text)`` for every line a ``-U0`` diff removes from ``rel``."""
    hunk = re.compile(r"^@@ -(\d+)(?:,(\d+))? ")
    removed: list[tuple[int, str]] = []
    active = False
    in_hunk = False
    old_line: int | None = None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            active = line.endswith(f" b/{rel}")
            in_hunk = False
            old_line = None
            continue
        if not active:
            continue
        match = hunk.match(line)
        if match:
            in_hunk = True
            old_line = int(match.group(1))
            continue
        if not in_hunk or old_line is None:
            continue
        if line.startswith("+"):
            continue
        if line.startswith("-"):
            removed.append((old_line, line[1:]))
            old_line += 1
        elif line.startswith(" "):
            old_line += 1
    return removed


#: The first ``## Phase P<n>`` section that is part of the amendable region.
#: P32's record is the first phase written under the amendable-region rule;
#: every later phase inherits it, so no literal phase-number list is consulted.
AMENDABLE_PHASE_FLOOR = 32

_PHASE_HEADING = re.compile(r"^Phase P(\d+)\b")


def amendable_line_numbers(head_text: str) -> set[int] | None:
    """1-based line numbers of ``head_text``'s amendable region.

    The region is HEAD's ``### D1 …`` session block plus every
    ``## Phase P<n> …`` section whose ``n`` is at least
    ``AMENDABLE_PHASE_FLOOR`` (32) — the phase records a later phase may amend
    in place. ``None`` when ``head_text`` has no D1 block: an unattributable
    diff can never pass.
    """
    block = d1_block(head_text)
    if block is None:
        return None
    allowed = set(range(block["start"], block["end"] + 1))
    for candidate in heading_blocks(head_text):
        match = _PHASE_HEADING.match(candidate["title"])
        if match is None:
            continue
        if int(match.group(1)) >= AMENDABLE_PHASE_FLOOR:
            allowed.update(range(candidate["start"], candidate["end"] + 1))
    return allowed


def outside_amendable_removals(
    head_text: str, diff_text: str, rel: str
) -> list[tuple[int, str]]:
    """Removals in ``rel`` whose old line number is outside HEAD's amendable region.

    The region is HEAD's ``### D1 …`` block plus every ``## Phase P<n>``
    section with ``n >= AMENDABLE_PHASE_FLOOR``. With no D1 block in
    ``head_text`` every removal is reported — an unattributable diff can never
    pass.
    """
    removed = removed_old_lines(diff_text, rel)
    allowed = amendable_line_numbers(head_text)
    if allowed is None:
        return removed
    return [(number, line) for number, line in removed if number not in allowed]
