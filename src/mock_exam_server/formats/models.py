"""Data models for quizzes, sessions, reviews, and error types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

QuestionType = Literal["mc", "free", "card"]
SessionMode = Literal["exam", "practice"]
SessionStatus = Literal["in_progress", "submitted"]
McResult = Literal["correct", "incorrect"]


@dataclass(frozen=True)
class Option:
    """An answer option for a multiple-choice question."""

    text: str
    correct: bool


@dataclass
class Question:
    """A single question within a quiz."""

    question_id: str
    quiz_id: str
    type: QuestionType
    question_md: str
    title: str | None = None
    tags: list[str] = field(default_factory=list)
    points: float = 1.0
    reference: str | None = None
    options: list[Option] = field(default_factory=list)
    solution_md: str | None = None
    rubric_md: str | None = None
    explanation_md: str | None = None
    shuffle: bool = True
    line: int | None = None


@dataclass
class Quiz:
    """A parsed quiz from quizzes/*.md."""

    quiz_id: str
    title: str
    questions: list[Question]
    tags: list[str] = field(default_factory=list)
    time_min: int | None = None
    source: str | None = None
    format_version: int = 1
    path: Path | None = None


@dataclass
class Answer:
    """An answer to a question within a session."""

    answer_id: str
    question_id: str
    type: QuestionType
    question_copy_md: str
    tags: list[str] = field(default_factory=list)
    max_points: float = 1.0
    reference: str | None = None
    duration_s: int | None = None
    answer_text: str | None = None
    selected: list[str] = field(default_factory=list)
    correct: list[str] = field(default_factory=list)
    result: McResult | None = None
    self_rating: int | None = None
    guessed: bool = False
    solution_md: str | None = None
    rubric_md: str | None = None


@dataclass(frozen=True)
class ReportedQuestion:
    """A question flagged by the learner as broken or unclear."""

    question_id: str
    comment: str
    reason: str | None = None


@dataclass
class Session:
    """An exam or practice attempt (sessions/<session_id>.md)."""

    session_id: str
    quiz_id: str
    quiz_title: str
    mode: SessionMode
    status: SessionStatus
    started_at: str
    answers: list[Answer] = field(default_factory=list)
    submitted_at: str | None = None
    time_min: int | None = None
    overtime_s: int | None = None
    duration_s: int | None = None
    app_version: str = "0.1.0"
    format_version: int | None = 1
    reported: list[ReportedQuestion] = field(default_factory=list)
    path: Path | None = None


@dataclass(frozen=True)
class Notice:
    """Warning or error recorded during fault-tolerant review parsing."""

    kind: str
    message: str
    line: int | None = None
    answer_id: str | None = None
    path: Path | None = None

    def __str__(self) -> str:
        parts: list[str] = []
        if self.path is not None:
            loc = str(self.path)
            if self.line is not None:
                loc = f"{loc}:{self.line}"
            parts.append(loc)
        elif self.line is not None:
            parts.append(f"Line {self.line}")
        if self.answer_id:
            parts.append(f"[{self.answer_id}]")
        prefix = " ".join(parts)
        return f"{prefix}: {self.message}" if prefix else self.message


@dataclass
class ReviewEntry:
    """Grading feedback for a single answer from an LLM review."""

    answer_id: str
    points: float | None = None
    error_types: list[str] = field(default_factory=list)
    unknown_error_types: list[str] = field(default_factory=list)
    feedback_md: str = ""
    line: int | None = None


@dataclass(frozen=True)
class Recommendation:
    """An actionable next study step from ## Recommendations."""

    text: str
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class QuestionCorrection:
    """Suggested fix for a question or reference solution."""

    question_id: str
    note: str


@dataclass(frozen=True)
class NewErrorTypeSuggestion:
    """Suggested new error type from ## Suggested Error Types."""

    slug: str
    description: str


@dataclass
class Review:
    """A parsed LLM review from reviews/<session_id>.md."""

    session_id: str
    date: str
    reviewed_by: str | None = None
    format_version: int | None = 1
    overall_md: str | None = None
    overall_points_text: str | None = None
    entries: dict[str, ReviewEntry] = field(default_factory=dict)
    recommendations: list[Recommendation] = field(default_factory=list)
    question_corrections: list[QuestionCorrection] = field(default_factory=list)
    new_error_types: list[NewErrorTypeSuggestion] = field(default_factory=list)
    notices: list[Notice] = field(default_factory=list)
    path: Path | None = None


@dataclass(frozen=True)
class ErrorType:
    """An entry in the error-type catalog."""

    slug: str
    category: str
    description: str
    line: int | None = None


@dataclass
class ErrorTypeCatalog:
    """The parsed error-type catalog (error-types.md)."""

    entries: dict[str, ErrorType] = field(default_factory=dict)
    format_version: int | None = 1
    path: Path | None = None

    def __contains__(self, slug: object) -> bool:
        return slug in self.entries

    def __len__(self) -> int:
        return len(self.entries)

    def get(self, slug: str) -> ErrorType | None:
        return self.entries.get(slug)
