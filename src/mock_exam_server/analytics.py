"""Cross-session analytics and deterministic analytics.md generation."""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from mock_exam_server.formats.common import format_number
from mock_exam_server.formats.models import (
    Answer,
    NewErrorTypeSuggestion,
    QuestionCorrection,
    Recommendation,
    ReportedQuestion,
    Review,
    Session,
)
from mock_exam_server.storage import Dataset


@dataclass(frozen=True)
class SessionSummary:
    session_id: str
    quiz_id: str
    quiz_title: str
    date: str
    status: str
    reviewed: bool
    earned: float
    max_points: float
    score: float | None


@dataclass(frozen=True)
class ErrorTypeStats:
    slug: str
    description: str
    in_catalog: bool
    total_count: int
    count_30d: int
    share: float
    trend: str
    last_seen: str


@dataclass(frozen=True)
class TagStats:
    tag: str
    answers: int
    points_earned: float
    points_max: float
    score_pct: float
    mc_total: int
    mc_incorrect: int
    mc_error_rate: float | None
    error_share: float
    top_error_type: str | None
    weakness: float


@dataclass(frozen=True)
class OpenRecommendation:
    date: str
    session_id: str
    recommendation: Recommendation


@dataclass(frozen=True)
class WeakQuestion:
    question_id: str
    miss_count: int
    last_seen: str


@dataclass
class AnalyticsData:
    total_sessions: int = 0
    reviewed_count: int = 0
    unreviewed_count: int = 0
    in_progress_count: int = 0
    total_earned: float = 0.0
    total_max: float = 0.0
    overall_score: float | None = None
    recent_sessions: list[SessionSummary] = field(default_factory=list)
    error_types: list[ErrorTypeStats] = field(default_factory=list)
    topics: list[TagStats] = field(default_factory=list)
    open_recommendations: list[OpenRecommendation] = field(default_factory=list)
    repeated_missed_questions: list[WeakQuestion] = field(default_factory=list)
    unreviewed_sessions: list[Session] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    reported_questions: list[tuple[str, ReportedQuestion]] = field(default_factory=list)
    question_corrections: list[tuple[str, QuestionCorrection]] = field(default_factory=list)
    new_error_types: list[tuple[str, NewErrorTypeSuggestion]] = field(default_factory=list)


def _date_from_iso(text: str | None) -> dt.date | None:
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def needs_llm_review(session: Session) -> bool:
    """Return True if a session has free-text or answered flashcard questions."""
    return any(
        a.type == "free"
        or (a.type == "card" and (session.mode == "exam" or a.answer_text is not None))
        for a in session.answers
    )


def is_session_reviewed(session: Session, reviews: dict[str, Review]) -> bool:
    if session.status != "submitted":
        return False
    if session.session_id in reviews:
        return True
    return not needs_llm_review(session)


def _answer_points(
    answer: Answer, review: Review | None
) -> tuple[float | None, list[str]]:
    """Return (earned_points_or_None, error_types) for a single answer."""
    entry = review.entries.get(answer.answer_id) if review is not None else None
    error_types = list(entry.error_types) if entry is not None else []

    if answer.type == "mc":
        if answer.result == "correct":
            return answer.max_points, error_types
        if answer.result == "incorrect":
            return 0.0, error_types
        return None, error_types

    if entry is not None and entry.points is not None:
        return entry.points, error_types
    return None, error_types


def compute_session_points(
    session: Session, review: Review | None
) -> tuple[float, float, float | None]:
    """Compute (earned, max_points, score_ratio) across all graded answers in a session."""
    earned = 0.0
    max_p = 0.0
    for answer in session.answers:
        pts, _ = _answer_points(answer, review)
        if pts is not None:
            earned += pts
            max_p += answer.max_points
    score = (earned / max_p) if max_p > 0 else None
    return earned, max_p, score


def compute_analytics(
    dataset: Dataset, today: dt.date | None = None
) -> AnalyticsData:
    """Compute all analytics metrics purely from parsed Markdown files."""
    result = AnalyticsData()
    sessions_list = list(dataset.sessions.values())
    result.total_sessions = len(sessions_list)

    if today is None:
        all_dates = [
            d
            for d in (
                [_date_from_iso(r.date) for r in dataset.reviews.values()]
                + [_date_from_iso(s.submitted_at or s.started_at) for s in sessions_list]
            )
            if d is not None
        ]
        today = max(all_dates) if all_dates else dt.date.today()
    cutoff_30d = today - dt.timedelta(days=30)

    # 1. Session overview & unreviewed queue
    submitted_summaries: list[SessionSummary] = []

    for session in sessions_list:
        rev = dataset.reviews.get(session.session_id)
        if session.status == "in_progress":
            result.in_progress_count += 1
        elif is_session_reviewed(session, dataset.reviews):
            result.reviewed_count += 1
            earned, mx, score = compute_session_points(session, rev)
            result.total_earned += earned
            result.total_max += mx
            submitted_summaries.append(
                SessionSummary(
                    session_id=session.session_id,
                    quiz_id=session.quiz_id,
                    quiz_title=session.quiz_title,
                    date=(session.submitted_at or session.started_at)[:10],
                    status=session.status,
                    reviewed=True,
                    earned=earned,
                    max_points=mx,
                    score=score,
                )
            )
        else:
            result.unreviewed_count += 1
            result.unreviewed_sessions.append(session)
            earned, mx, score = compute_session_points(session, rev)
            submitted_summaries.append(
                SessionSummary(
                    session_id=session.session_id,
                    quiz_id=session.quiz_id,
                    quiz_title=session.quiz_title,
                    date=(session.submitted_at or session.started_at)[:10],
                    status=session.status,
                    reviewed=False,
                    earned=earned,
                    max_points=mx,
                    score=score,
                )
            )

        for report in session.reported:
            result.reported_questions.append((session.session_id, report))

    if result.total_max > 0:
        result.overall_score = result.total_earned / result.total_max
    result.recent_sessions = submitted_summaries[:5]

    # 2. Error-type statistics
    et_total: Counter[str] = Counter()
    et_30d: Counter[str] = Counter()
    et_prior: Counter[str] = Counter()
    et_last: dict[str, str] = {}

    for session_id, rev in dataset.reviews.items():
        rev_date = _date_from_iso(rev.date)
        date_str = rev.date[:10]
        for entry in rev.entries.values():
            for et in entry.error_types:
                et_total[et] += 1
                if rev_date is not None and rev_date >= cutoff_30d:
                    et_30d[et] += 1
                else:
                    et_prior[et] += 1
                if et not in et_last or date_str > et_last[et]:
                    et_last[et] = date_str

        for qc in rev.question_corrections:
            result.question_corrections.append((session_id, qc))
        for net in rev.new_error_types:
            result.new_error_types.append((session_id, net))
        for n in rev.notices:
            result.issues.append(str(n))

    total_et_count = sum(et_total.values())
    for slug, count in sorted(et_total.items(), key=lambda kv: (-kv[1], kv[0])):
        cat_entry = dataset.catalog.get(slug)
        n_30 = et_30d[slug]
        n_prior = et_prior[slug]
        if n_prior == 0 and n_30 > 0:
            trend = "new"
        elif n_30 > n_prior:
            trend = "↑"
        elif n_30 < n_prior:
            trend = "↓"
        else:
            trend = "→"
        result.error_types.append(
            ErrorTypeStats(
                slug=slug,
                description=(
                    cat_entry.description if cat_entry is not None else "not in catalog"
                ),
                in_catalog=cat_entry is not None,
                total_count=count,
                count_30d=n_30,
                share=(count / total_et_count) if total_et_count > 0 else 0.0,
                trend=trend,
                last_seen=et_last.get(slug, ""),
            )
        )

    # 3. Weakest topics (tags with >= 3 graded answers) & repeatedly missed questions
    tag_data: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "answers": 0,
            "earned": 0.0,
            "max": 0.0,
            "mc_total": 0,
            "mc_incorrect": 0,
            "with_error": 0,
            "error_types": Counter(),
        }
    )
    question_missed: Counter[str] = Counter()
    question_last: dict[str, str] = {}

    for session in sessions_list:
        if session.status != "submitted":
            continue
        rev = dataset.reviews.get(session.session_id)
        date_str = (session.submitted_at or session.started_at)[:10]

        for answer in session.answers:
            pts, ets = _answer_points(answer, rev)
            if pts is None:
                continue

            is_weak = (
                (answer.type == "mc" and answer.result == "incorrect")
                or (
                    answer.type != "mc"
                    and answer.max_points > 0
                    and (pts / answer.max_points) < 0.5
                )
            )
            if is_weak:
                question_missed[answer.question_id] += 1
                if (
                    answer.question_id not in question_last
                    or date_str > question_last[answer.question_id]
                ):
                    question_last[answer.question_id] = date_str

            for tag in answer.tags:
                d = tag_data[tag]
                d["answers"] += 1
                d["earned"] += pts
                d["max"] += answer.max_points
                if answer.type == "mc":
                    d["mc_total"] += 1
                    if answer.result == "incorrect":
                        d["mc_incorrect"] += 1
                if ets:
                    d["with_error"] += 1
                    for et in ets:
                        d["error_types"][et] += 1

    for tag, d in tag_data.items():
        if d["answers"] < 3 or d["max"] <= 0:
            continue
        score_pct = d["earned"] / d["max"]
        error_share = d["with_error"] / d["answers"]
        weakness = 0.6 * (1.0 - score_pct) + 0.4 * error_share
        mc_rate = (d["mc_incorrect"] / d["mc_total"]) if d["mc_total"] > 0 else None
        top_et = d["error_types"].most_common(1)[0][0] if d["error_types"] else None
        result.topics.append(
            TagStats(
                tag=tag,
                answers=d["answers"],
                points_earned=d["earned"],
                points_max=d["max"],
                score_pct=score_pct,
                mc_total=d["mc_total"],
                mc_incorrect=d["mc_incorrect"],
                mc_error_rate=mc_rate,
                error_share=error_share,
                top_error_type=top_et,
                weakness=weakness,
            )
        )
    result.topics.sort(key=lambda t: (-t.weakness, t.tag))

    for qid, count in sorted(question_missed.items(), key=lambda kv: (-kv[1], kv[0])):
        if count >= 2:
            result.repeated_missed_questions.append(
                WeakQuestion(
                    question_id=qid,
                    miss_count=count,
                    last_seen=question_last.get(qid, ""),
                )
            )

    # 4. Open recommendations from the 3 most recent reviews
    sorted_reviews = sorted(
        dataset.reviews.values(),
        key=lambda r: (r.date, r.session_id),
        reverse=True,
    )
    for rev in sorted_reviews[:3]:
        for rec in rev.recommendations:
            result.open_recommendations.append(
                OpenRecommendation(date=rev.date[:10], session_id=rev.session_id, recommendation=rec)
            )

    # 5. Parse issues & cloud sync conflicts
    for err in (
        dataset.catalog_errors
        + dataset.quiz_errors
        + dataset.session_errors
        + dataset.review_errors
    ):
        result.issues.append(str(err))
    for conflict_path in dataset.conflict_files:
        result.issues.append(
            f"Cloud sync conflict file detected and ignored: {conflict_path.name}"
        )

    return result


def _percent(value: float | None) -> str:
    if value is None:
        return "–"
    return f"{round(value * 100)}%"


def write_analytics_md(data: AnalyticsData) -> str:
    """Generate analytics.md deterministically in Obsidian-compatible Markdown."""
    lines: list[str] = [
        "---",
        "exam: analytics",
        "format: 1",
        "---",
        "",
        "# Markdown Mock Exam Server – Analytics",
        "",
        "## 1. Overview",
        f"- Total sessions: {data.total_sessions} "
        f"(reviewed: {data.reviewed_count}, awaiting review: {data.unreviewed_count}, "
        f"in progress: {data.in_progress_count})",
        f"- Overall score: {_percent(data.overall_score)} "
        f"({format_number(data.total_earned)} / {format_number(data.total_max)} pts)",
    ]

    if data.recent_sessions:
        lines.append("")
        lines.append("### Recent Sessions")
        lines.append("| Date | Session | Quiz | Status | Points | Score |")
        lines.append("|---|---|---|---|---|---|")
        for s in data.recent_sessions:
            status_text = "reviewed" if s.reviewed else "awaiting review"
            points_text = (
                f"{format_number(s.earned)} / {format_number(s.max_points)}"
                if s.max_points > 0
                else "–"
            )
            lines.append(
                f"| {s.date} | `{s.session_id}` | {s.quiz_title} | {status_text} "
                f"| {points_text} | {_percent(s.score)} |"
            )

    lines.append("")
    lines.append("## 2. Error Types")
    if data.error_types:
        lines.append("| Slug | Description | 30 Days | Total | Share | Trend | Last Seen |")
        lines.append("|---|---|---:|---:|---:|:---:|---|")
        for et in data.error_types:
            desc = et.description if et.in_catalog else f"_{et.description}_"
            lines.append(
                f"| `{et.slug}` | {desc} | {et.count_30d} | {et.total_count} "
                f"| {_percent(et.share)} | {et.trend} | {et.last_seen} |"
            )
    else:
        lines.append("_No error types recorded yet._")

    lines.append("")
    lines.append("## 3. Weakest Topics (Tags with ≥ 3 Graded Answers)")
    if data.topics:
        lines.append("| Tag | Answers | Score | MC Error Rate | Top Error Type | Weakness |")
        lines.append("|---|---:|---:|---:|---|---:|")
        for t in data.topics:
            top_et = f"`{t.top_error_type}`" if t.top_error_type else "–"
            lines.append(
                f"| `{t.tag}` | {t.answers} | {_percent(t.score_pct)} "
                f"| {_percent(t.mc_error_rate)} | {top_et} | {t.weakness:.2f} |"
            )
    else:
        lines.append("_No tag has at least 3 graded answers yet._")

    lines.append("")
    lines.append("## 4. Open Recommendations (Last 3 Reviews)")
    if data.open_recommendations:
        for idx, rec_item in enumerate(data.open_recommendations, start=1):
            tag_suffix = (
                " " + " ".join(f"`{t}`" for t in rec_item.recommendation.tags)
                if rec_item.recommendation.tags
                else ""
            )
            lines.append(f"{idx}. ({rec_item.date}) {rec_item.recommendation.text}{tag_suffix}")
    else:
        lines.append("_No recommendations recorded yet._")

    lines.append("")
    lines.append("## 5. Repeatedly Missed Questions")
    if data.repeated_missed_questions:
        lines.append("| Question ID | Times Missed / Weak | Last Seen |")
        lines.append("|---|---:|---|")
        for q in data.repeated_missed_questions:
            lines.append(f"| `{q.question_id}` | {q.miss_count} | {q.last_seen} |")
    else:
        lines.append("_No question has been missed multiple times yet._")

    lines.append("")
    lines.append("## 6. Unreviewed Sessions")
    if data.unreviewed_sessions:
        for s in data.unreviewed_sessions:
            lines.append(f"- `sessions/{s.session_id}.md` ({s.quiz_title})")
    else:
        lines.append("_All submitted sessions have been reviewed._")

    lines.append("")
    lines.append("## 7. Parse Issues & Flagged Questions")
    has_section7 = False
    if data.issues:
        has_section7 = True
        lines.append("### Parse Issues")
        for issue in data.issues:
            lines.append(f"- {issue}")
    if data.reported_questions:
        has_section7 = True
        lines.append("### Reported Questions")
        for sid, rep in data.reported_questions:
            reason = f" ({rep.reason})" if rep.reason else ""
            lines.append(f"- `{rep.question_id}`{reason} in `{sid}`: {rep.comment}")
    if data.question_corrections:
        has_section7 = True
        lines.append("### Question Corrections (from LLM)")
        for sid, qc in data.question_corrections:
            lines.append(f"- `{qc.question_id}` (from `{sid}`): {qc.note}")
    if data.new_error_types:
        has_section7 = True
        lines.append("### Suggested New Error Types")
        for sid, net in data.new_error_types:
            lines.append(f"- `{net.slug}` (from `{sid}`): {net.description}")
    if not has_section7:
        lines.append("_No issues or open flags._")

    return "\n".join(lines) + "\n"
