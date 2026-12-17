"""File-based storage: one folder per procedure and per session, JSON + JPEG files."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from .schemas import Procedure, Session

T = TypeVar("T")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def safe_id(value: str) -> str:
    if not _SAFE_ID.match(value):
        raise ValueError(f"invalid id: {value!r}")
    return value


def safe_name(value: str) -> str:
    if not _SAFE_NAME.match(value) or ".." in value:
        raise ValueError(f"invalid file name: {value!r}")
    return value


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class Store:
    def __init__(self, data_dir: Path):
        self.root = data_dir
        self.procedures_dir = data_dir / "procedures"
        self.sessions_dir = data_dir / "sessions"
        self.procedures_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # -- procedures ---------------------------------------------------------

    def procedure_dir(self, procedure_id: str) -> Path:
        return self.procedures_dir / safe_id(procedure_id)

    def frame_path(self, procedure_id: str, step_id: str) -> Path:
        return self.procedure_dir(procedure_id) / "frames" / f"{safe_id(step_id)}.jpg"

    def save_procedure(self, procedure: Procedure) -> None:
        d = self.procedure_dir(procedure.id)
        (d / "frames").mkdir(parents=True, exist_ok=True)
        with self._lock:
            _atomic_write(d / "procedure.json", procedure.model_dump_json(indent=2).encode())

    def get_procedure(self, procedure_id: str) -> Procedure | None:
        try:
            p = self.procedure_dir(procedure_id) / "procedure.json"
        except ValueError:
            return None
        if not p.exists():
            return None
        return Procedure.model_validate_json(p.read_text())

    def list_procedures(self) -> list[Procedure]:
        out = []
        for p in self.procedures_dir.glob("*/procedure.json"):
            try:
                out.append(Procedure.model_validate_json(p.read_text()))
            except Exception:
                continue
        return sorted(out, key=lambda p: p.created_at, reverse=True)

    def update_procedure(self, procedure_id: str, fn: Callable[[Procedure], T]) -> tuple[Procedure, T]:
        with self._lock:
            proc = self.get_procedure(procedure_id)
            if proc is None:
                raise KeyError(procedure_id)
            result = fn(proc)
            self.save_procedure(proc)
            return proc, result

    def delete_procedure(self, procedure_id: str) -> None:
        with self._lock:
            shutil.rmtree(self.procedure_dir(procedure_id), ignore_errors=True)

    # -- sessions -----------------------------------------------------------

    def session_dir(self, session_id: str) -> Path:
        return self.sessions_dir / safe_id(session_id)

    def session_frame_path(self, session_id: str, name: str) -> Path:
        return self.session_dir(session_id) / "frames" / safe_name(name)

    def save_session(self, session: Session) -> None:
        d = self.session_dir(session.id)
        (d / "frames").mkdir(parents=True, exist_ok=True)
        with self._lock:
            _atomic_write(d / "session.json", session.model_dump_json(indent=2).encode())

    def get_session(self, session_id: str) -> Session | None:
        try:
            p = self.session_dir(session_id) / "session.json"
        except ValueError:
            return None
        if not p.exists():
            return None
        return Session.model_validate_json(p.read_text())

    def list_sessions(self) -> list[Session]:
        out = []
        for p in self.sessions_dir.glob("*/session.json"):
            try:
                out.append(Session.model_validate_json(p.read_text()))
            except Exception:
                continue
        return sorted(out, key=lambda s: s.started_at, reverse=True)

    def update_session(self, session_id: str, fn: Callable[[Session], T]) -> tuple[Session, T]:
        """Read, change and save a session under the lock, so concurrent requests don't lose updates."""
        with self._lock:
            session = self.get_session(session_id)
            if session is None:
                raise KeyError(session_id)
            result = fn(session)
            self.save_session(session)
            return session, result

    def save_session_frame(self, session_id: str, name: str, data: bytes) -> str:
        path = self.session_frame_path(session_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return name


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
