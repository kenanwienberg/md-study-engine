"""In-memory dataset cache, local draft cache, atomic writes, and conflict protection."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mock_exam_server.config import (
    DEFAULT_TIMEZONE,
    current_time,
    default_cache_dir,
    initialize_data_dir,
    is_legacy_layout,
)
from mock_exam_server.formats.common import (
    FormatError,
    FormatException,
    detect_document_type,
)
from mock_exam_server.formats.error_types import parse_error_types
from mock_exam_server.formats.models import (
    ErrorTypeCatalog,
    Quiz,
    Review,
    Session,
)
from mock_exam_server.formats.quiz import check_quizzes_uniqueness, parse_quiz
from mock_exam_server.formats.review import parse_review, validate_review
from mock_exam_server.formats.session import parse_session, write_session

SYNC_CONFLICT_PATTERN = re.compile(r" \(\d+\)\.md$")


@dataclass
class Dataset:
    """Full in-memory state of all parsed Markdown files in a data directory."""

    quizzes: dict[str, Quiz] = field(default_factory=dict)
    quiz_errors: list[FormatError] = field(default_factory=list)
    sessions: dict[str, Session] = field(default_factory=dict)
    session_errors: list[FormatError] = field(default_factory=list)
    reviews: dict[str, Review] = field(default_factory=dict)
    review_errors: list[FormatError] = field(default_factory=list)
    catalog: ErrorTypeCatalog = field(default_factory=ErrorTypeCatalog)
    catalog_errors: list[FormatError] = field(default_factory=list)
    conflict_files: list[Path] = field(default_factory=list)
    restored_drafts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SaveResult:
    """Result returned when writing a session file to the data directory."""

    session: Session
    path: Path
    conflict: bool = False
    warning: str | None = None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, content: str, retries: int = 5) -> str:
    """Write UTF-8/LF content atomically via a temporary file in the same folder.

    Includes short retries against transient file locks (e.g. Google Drive / Windows).
    Returns the SHA-256 hex digest of the written bytes.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.replace("\r\n", "\n").encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")

    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())

        last_err: OSError | None = None
        for attempt in range(retries):
            try:
                os.replace(tmp, path)
                return sha256_bytes(data)
            except OSError as exc:
                last_err = exc
                if attempt + 1 < retries:
                    time.sleep(0.05 * (attempt + 1))
        assert last_err is not None
        raise last_err
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class Storage:
    """Manages incremental cached reads and conflict-safe atomic writes."""

    def __init__(
        self,
        data_dir: Path,
        cache_dir: Path | None = None,
        timezone: str = DEFAULT_TIMEZONE,
    ) -> None:
        self.data_dir = data_dir
        self.cache_dir = cache_dir or default_cache_dir()
        self.draft_dir = self.cache_dir / "drafts"
        self.timezone = timezone

        # path -> (mtime_ns, size, sha256, parsed_obj_or_exception)
        self._file_cache: dict[Path, tuple[int, int, str, Any]] = {}
        self._known_hashes: dict[Path, str] = {}
        self.dataset: Dataset = Dataset()

    def initialize(self) -> None:
        initialize_data_dir(self.data_dir)

    def _read_cached(self, path: Path, parser_fn: Any, force: bool) -> tuple[str, Any]:
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        if not force and path in self._file_cache:
            old_mtime, old_size, old_hash, old_obj = self._file_cache[path]
            if (old_mtime, old_size) == key:
                return old_hash, old_obj

        raw_bytes = path.read_bytes()
        file_hash = sha256_bytes(raw_bytes)
        text = raw_bytes.decode("utf-8")
        try:
            obj = parser_fn(text, path)
        except FormatException as exc:
            obj = exc

        self._file_cache[path] = (stat.st_mtime_ns, stat.st_size, file_hash, obj)
        return file_hash, obj

    def _draft_path(self, session_id: str) -> Path:
        return self.draft_dir / f"{session_id}.md"

    def save_draft_local(self, session: Session) -> Path:
        """Save an in-progress draft locally in the cache directory (no cloud sync)."""
        path = self._draft_path(session.session_id)
        atomic_write(path, write_session(session))
        self.dataset.sessions[session.session_id] = session
        return path

    def delete_draft_local(self, session_id: str) -> None:
        path = self._draft_path(session_id)
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    def _sessions_write_dir(self) -> Path:
        if is_legacy_layout(self.data_dir):
            return self.data_dir / "sitzungen"
        return self.data_dir / "sessions"

    def _analytics_write_path(self) -> Path:
        if is_legacy_layout(self.data_dir):
            return self.data_dir / "auswertung.md"
        return self.data_dir / "analytics.md"

    def quiz_roots(self) -> list[Path]:
        roots: list[Path] = []
        for name in ("quizzes", "quizze"):
            p = self.data_dir / name
            if p.is_dir():
                roots.append(p)
        return roots

    def load_all(self, force: bool = False) -> Dataset:
        """Incrementally load all Markdown files from the data directory."""
        self.initialize()
        if force:
            self._file_cache.clear()

        dataset = Dataset()
        seen_paths: set[Path] = set()

        # 1. Error-type catalog
        for catalog_name in ("error-types.md", "fehlertypen.md"):
            catalog_path = self.data_dir / catalog_name
            if catalog_path.is_file():
                seen_paths.add(catalog_path)
                _, result = self._read_cached(catalog_path, parse_error_types, force)
                if isinstance(result, FormatException):
                    dataset.catalog_errors.extend(result.errors)
                else:
                    dataset.catalog = result
                break

        # 2. Quizzes (recursive)
        parsed_quizzes: list[Quiz] = []
        for quiz_dir in self.quiz_roots():
            for path in sorted(quiz_dir.rglob("*.md")):
                if not path.is_file():
                    continue
                if SYNC_CONFLICT_PATTERN.search(path.name):
                    dataset.conflict_files.append(path)
                    continue
                seen_paths.add(path)

                def _parse_quiz_if_marked(text: str, p: Path) -> Quiz | None:
                    if detect_document_type(text) != "quiz":
                        return None
                    return parse_quiz(text, path=p)

                _, result = self._read_cached(path, _parse_quiz_if_marked, force)
                if isinstance(result, FormatException):
                    dataset.quiz_errors.extend(result.errors)
                elif result is not None:
                    parsed_quizzes.append(result)

        dup_map = check_quizzes_uniqueness(parsed_quizzes)
        bad_quiz_paths = set(dup_map.keys())
        for err_list in dup_map.values():
            dataset.quiz_errors.extend(err_list)

        for quiz in parsed_quizzes:
            key: Path | str = quiz.path if quiz.path is not None else quiz.quiz_id
            if key not in bad_quiz_paths:
                dataset.quizzes[quiz.quiz_id] = quiz

        # 3. Sessions
        parsed_sessions: list[Session] = []
        for dir_name in ("sessions", "sitzungen"):
            session_dir = self.data_dir / dir_name
            if not session_dir.is_dir():
                continue
            for path in sorted(session_dir.glob("*.md")):
                if not path.is_file():
                    continue
                if SYNC_CONFLICT_PATTERN.search(path.name):
                    dataset.conflict_files.append(path)
                    continue
                seen_paths.add(path)

                def _parse_session_if_marked(text: str, p: Path) -> Session | None:
                    if detect_document_type(text) != "session":
                        return None
                    return parse_session(text, path=p)

                file_hash, result = self._read_cached(path, _parse_session_if_marked, force)
                if isinstance(result, FormatException):
                    dataset.session_errors.extend(result.errors)
                elif result is not None:
                    self._known_hashes[path] = file_hash
                    session = result
                    if session.status == "in_progress":
                        draft = self._draft_path(session.session_id)
                        if draft.is_file():
                            try:
                                if draft.stat().st_mtime_ns > path.stat().st_mtime_ns:
                                    draft_obj = parse_session(
                                        draft.read_text(encoding="utf-8"), path=path
                                    )
                                    if draft_obj.status == "in_progress":
                                        session = draft_obj
                                        dataset.restored_drafts.append(session.session_id)
                            except (OSError, FormatException):
                                pass
                    parsed_sessions.append(session)

        parsed_sessions.sort(key=lambda s: (s.started_at, s.session_id), reverse=True)
        for session in parsed_sessions:
            dataset.sessions[session.session_id] = session

        # 4. Reviews
        for dir_name in ("reviews", "bewertungen"):
            review_dir = self.data_dir / dir_name
            if not review_dir.is_dir():
                continue
            for path in sorted(review_dir.glob("*.md")):
                if not path.is_file():
                    continue
                if SYNC_CONFLICT_PATTERN.search(path.name):
                    dataset.conflict_files.append(path)
                    continue
                seen_paths.add(path)

                def _parse_review_if_marked(text: str, p: Path) -> Review | None:
                    if detect_document_type(text) != "review":
                        return None
                    return parse_review(text, path=p)

                _, result = self._read_cached(path, _parse_review_if_marked, force)
                if isinstance(result, FormatException):
                    dataset.review_errors.extend(result.errors)
                elif result is not None:
                    matching_session = dataset.sessions.get(result.session_id)
                    validated = validate_review(
                        result,
                        session=matching_session,
                        catalog=dataset.catalog if len(dataset.catalog) > 0 else None,
                    )
                    dataset.reviews[validated.session_id] = validated

        for old_path in list(self._file_cache):
            if old_path not in seen_paths:
                self._file_cache.pop(old_path, None)

        self.dataset = dataset
        return dataset

    def generate_session_id(self, quiz_id: str, now: dt.datetime | None = None) -> str:
        """Generate a collision-free session ID (YYYY-MM-DD_HHMM_<quiz_id>)."""
        timestamp = now or current_time(self.timezone)
        base = f"{timestamp.strftime('%Y-%m-%d_%H%M')}_{quiz_id}"
        session_dir = self._sessions_write_dir()
        session_dir.mkdir(parents=True, exist_ok=True)

        candidate = base
        counter = 2
        while (
            (self.data_dir / "sessions" / f"{candidate}.md").exists()
            or (self.data_dir / "sitzungen" / f"{candidate}.md").exists()
            or candidate in self.dataset.sessions
        ):
            candidate = f"{base}-{counter}"
            counter += 1
        return candidate

    def _next_conflict_id(self, base_id: str, session_dir: Path) -> str:
        counter = 1
        while True:
            candidate = f"{base_id}-conflict-{counter}"
            if not (session_dir / f"{candidate}.md").exists():
                return candidate
            counter += 1

    def save_session_file(
        self, session: Session, is_new: bool = False
    ) -> SaveResult:
        """Write a session atomically to sessions/ with external modification conflict protection."""
        session_dir = self._sessions_write_dir()
        session_dir.mkdir(parents=True, exist_ok=True)
        path = session.path or (session_dir / f"{session.session_id}.md")

        conflict = False
        warning: str | None = None

        if not is_new and path.is_file():
            current_hash = sha256_bytes(path.read_bytes())
            known_hash = self._known_hashes.get(path)
            if known_hash is not None and current_hash != known_hash:
                old_id = session.session_id
                new_id = self._next_conflict_id(old_id, session_dir)
                session.session_id = new_id
                for answer in session.answers:
                    if answer.answer_id.startswith(f"{old_id}#"):
                        answer.answer_id = new_id + answer.answer_id[len(old_id) :]
                path = session_dir / f"{new_id}.md"
                conflict = True
                warning = (
                    f"Session file '{old_id}.md' was modified externally (e.g. in Obsidian). "
                    f"It was not overwritten; your current progress was saved to '{path.name}' instead."
                )

        content = write_session(session)
        new_hash = atomic_write(path, content)
        session.path = path
        self._known_hashes[path] = new_hash

        stat = path.stat()
        self._file_cache[path] = (stat.st_mtime_ns, stat.st_size, new_hash, session)
        self.dataset.sessions[session.session_id] = session

        if session.status == "submitted":
            self.delete_draft_local(session.session_id)

        return SaveResult(
            session=session,
            path=path,
            conflict=conflict,
            warning=warning,
        )

    def write_analytics_if_changed(self, content: str) -> bool:
        """Write analytics.md only if its byte content actually changed."""
        path = self._analytics_write_path()
        target_bytes = content.replace("\r\n", "\n").encode("utf-8")
        if path.is_file():
            try:
                if path.read_bytes() == target_bytes:
                    return False
            except OSError:
                pass
        atomic_write(path, content)
        return True
