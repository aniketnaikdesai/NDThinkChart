"""
drawing_store.py
SQLite persistence for drawing_groups and drawings tables.
"""

import json
import time
from typing import Iterable, Optional

from data.db import db
from data.models import Drawing, DrawingGroup


class DrawingStore:

    # ── Groups ─────────────────────────────────────────────────────────────────

    @staticmethod
    def groups_for_symbol(symbol: str) -> list[DrawingGroup]:
        cursor = db.conn.cursor()
        cursor.execute(
            """
            SELECT id, symbol, name, seq_number, color, visible, locked, created_at
            FROM drawing_groups WHERE symbol=? ORDER BY seq_number ASC
            """,
            (symbol,),
        )
        return [
            DrawingGroup(
                id=row[0],
                symbol=row[1],
                name=row[2],
                seq_number=row[3],
                color=row[4],
                visible=bool(row[5]),
                locked=bool(row[6]),
                created_at=row[7],
            )
            for row in cursor.fetchall()
        ]

    @staticmethod
    def next_group_seq(symbol: str) -> int:
        groups = DrawingStore.groups_for_symbol(symbol)
        return max((g.seq_number for g in groups), default=0) + 1

    @staticmethod
    def create_group(symbol: str, name: str, seq_number: int,
                     color: Optional[str] = None) -> int:
        cursor = db.conn.cursor()
        cursor.execute(
            """
            INSERT INTO drawing_groups (symbol, name, seq_number, color, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (symbol, name, seq_number, color, int(time.time())),
        )
        db.conn.commit()
        return int(cursor.lastrowid)

    @staticmethod
    def update_group(group_id: int, **fields) -> None:
        """Update the group's four mutable fields.

        The boolean columns coerce a bool to int; a bool supplied for a text
        column is rejected, never silently stored as 1; an unknown field is
        rejected before any SQL (D100 / AC-D100.1). The statement's columns,
        placeholders and values all derive from the same filtered pair list,
        so a mismatch between them is unrepresentable.
        """
        allowed = {"name", "color", "visible", "locked"}
        unknown = sorted(set(fields) - allowed)
        if unknown:
            raise ValueError(
                f"update_group: unknown field(s): {', '.join(unknown)}"
            )
        pairs = [(key, value) for key, value in fields.items() if key in allowed]
        if not pairs:
            return
        values = []
        for key, value in pairs:
            if key in ("visible", "locked"):
                values.append(int(value) if isinstance(value, bool) else value)
            elif isinstance(value, bool):
                raise ValueError(f"update_group: {key} expects a string, got bool")
            else:
                values.append(value)
        assigns = [f"{key}=?" for key, _ in pairs]
        cursor = db.conn.cursor()
        cursor.execute(
            f"UPDATE drawing_groups SET {', '.join(assigns)} WHERE id=?",
            [*values, group_id],
        )
        db.conn.commit()

    @staticmethod
    def repaint_group_members(group_id: int, color: str) -> None:
        """Member-repaint for a group recolor (S-P9-4, owner decision (c) Both).

        One UPDATE over the group's current members: every drawing currently
        in the group gets the new stored color. Drawings that left the group
        earlier (group_id already NULL or reassigned) are untouched — the
        leave-group rule. No DDL, no migration.
        """
        cursor = db.conn.cursor()
        cursor.execute(
            "UPDATE drawings SET color=? WHERE group_id=?",
            (color, group_id),
        )
        db.conn.commit()

    @staticmethod
    def delete_group(group_id: int) -> None:
        # D130/S-P33-19: both statements are one transaction, so a failure on
        # the second rolls the first back instead of leaving the shared
        # connection mid-transaction for the next commit() to finish.
        with db.conn:
            db.conn.execute(
                "UPDATE drawings SET group_id=NULL WHERE group_id=?", (group_id,))
            db.conn.execute(
                "DELETE FROM drawing_groups WHERE id=?", (group_id,))

    # ── Drawings ───────────────────────────────────────────────────────────────

    @staticmethod
    def drawings_for_symbol(symbol: str) -> list[Drawing]:
        cursor = db.conn.cursor()
        cursor.execute(
            """
            SELECT id, symbol, kind, payload, color, label, group_id
            FROM drawings WHERE symbol=? ORDER BY id ASC
            """,
            (symbol,),
        )
        drawings = []
        for row in cursor.fetchall():
            try:
                payload = json.loads(row[3])
            except (TypeError, json.JSONDecodeError):
                payload = {}
            drawings.append(Drawing(
                id=row[0],
                symbol=row[1],
                kind=row[2],
                payload=payload,
                color=row[4],
                label=row[5] or "",
                group_id=row[6],
            ))
        return drawings

    @staticmethod
    def create_drawing(drawing: Drawing) -> int:
        cursor = db.conn.cursor()
        cursor.execute(
            """
            INSERT INTO drawings (symbol, kind, payload, color, label, group_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                drawing.symbol,
                drawing.kind,
                json.dumps(drawing.payload),
                drawing.color,
                drawing.label,
                drawing.group_id,
            ),
        )
        db.conn.commit()
        return int(cursor.lastrowid)

    @staticmethod
    def update_drawing(
        drawing_id: int,
        payload: dict,
        color: Optional[str] = None,
        label: Optional[str] = None,
        group_id: Optional[int] = None,
    ) -> None:
        """Update a drawing's payload and, optionally, its style fields.

        D27.10: colour/label/group edits from the settings path must persist.
        ``None`` means "unchanged" — omitted fields are never clobbered.
        """
        sets = ["payload=?"]
        values: list = [json.dumps(payload)]
        if color is not None:
            sets.append("color=?")
            values.append(color)
        if label is not None:
            sets.append("label=?")
            values.append(label)
        if group_id is not None:
            sets.append("group_id=?")
            values.append(group_id)
        values.append(drawing_id)
        cursor = db.conn.cursor()
        cursor.execute(
            f"UPDATE drawings SET {', '.join(sets)} WHERE id=?",
            values,
        )
        db.conn.commit()

    @staticmethod
    def delete_drawing(drawing_id: int) -> None:
        cursor = db.conn.cursor()
        cursor.execute("DELETE FROM drawings WHERE id=?", (drawing_id,))
        db.conn.commit()

    @staticmethod
    def delete_drawings(drawing_ids: Iterable[int]) -> None:
        ids = list(drawing_ids)
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        cursor = db.conn.cursor()
        cursor.execute(f"DELETE FROM drawings WHERE id IN ({placeholders})", ids)
        db.conn.commit()

    @staticmethod
    def assign_groups(drawing_ids: Iterable[int], group_id: Optional[int]) -> None:
        ids = list(drawing_ids)
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        cursor = db.conn.cursor()
        cursor.execute(
            f"UPDATE drawings SET group_id=? WHERE id IN ({placeholders})",
            [group_id, *ids],
        )
        db.conn.commit()