"""Persistent session storage (meta, turns, checkpoints path)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

from ..logging_setup import get_logger

log = get_logger("sessions.store")


class SessionStore:
    def __init__(self, root: Path, session_id: str) -> None:
        self.root = (root / session_id).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "undo").mkdir(exist_ok=True)

    @property
    def meta_path(self) -> Path:
        return self.root / "meta.json"

    @property
    def turns_path(self) -> Path:
        return self.root / "turns.jsonl"

    @property
    def checkpoints_path(self) -> Path:
        return self.root / "checkpoints.db"

    @property
    def undo_dir(self) -> Path:
        return self.root / "undo"

    def save_meta(self, meta: dict) -> None:
        try:
            self.meta_path.write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            # A failed meta write must not kill the turn already in progress.
            log.warning("session meta not saved (%s): %s", self.meta_path, exc)

    def load_meta(self) -> dict | None:
        if not self.meta_path.exists():
            return None
        try:
            return json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            # Corrupt/unreadable meta must not abort startup — skip this session.
            log.warning("session meta unreadable (%s): %s", self.meta_path, exc)
            return None

    def append_turn(self, role: str, content: str) -> None:
        line = json.dumps({"role": role, "content": content}, ensure_ascii=False)
        try:
            # Single write(): a crash mid-append can't leave a half-written line behind.
            with self.turns_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError as exc:
            # Losing one history line beats crashing the live session.
            log.warning("turn not persisted (%s): %s", self.turns_path, exc)

    def load_turns(self) -> list[dict]:
        if not self.turns_path.exists():
            return []
        try:
            raw = self.turns_path.read_text(encoding="utf-8")
        except OSError as exc:
            # Locked/unreadable file: treat as empty history instead of aborting.
            log.warning("session turns unreadable (%s): %s", self.turns_path, exc)
            return []
        out: list[dict] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                # Truncated final line from an interrupted write — drop it, keep history.
                log.warning("skipping malformed turn line in %s", self.turns_path)
        return out

    def pop_last_turns(self, count: int = 2) -> list[dict]:
        turns = self.load_turns()
        if not turns:
            return []
        removed = turns[-count:] if len(turns) >= count else turns[:]
        kept = turns[: len(turns) - len(removed)]
        with self.turns_path.open("w", encoding="utf-8") as f:
            for t in kept:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
        return removed

    @staticmethod
    def list_session_ids(sessions_root: Path) -> Iterator[str]:
        if not sessions_root.exists():
            return
        for p in sorted(sessions_root.iterdir()):
            if p.is_dir() and (p / "meta.json").exists():
                yield p.name
