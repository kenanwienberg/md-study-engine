"""FastAPI web application for dashboard, custom exam builder, exam mode, review, and analytics."""

from __future__ import annotations

import datetime as dt
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from mock_exam_server import __version__
from mock_exam_server.analytics import (
    AnalyticsData,
    compute_analytics,
    compute_session_points,
    is_session_reviewed,
    needs_llm_review,
    write_analytics_md,
)
from mock_exam_server.config import (
    DEFAULT_PORT,
    DEFAULT_TIMEZONE,
    Config,
    current_time_iso,
    initialize_data_dir,
    default_cache_dir,
    default_config_path,
    load_config,
    save_config,
)
from mock_exam_server.formats.common import format_number
from mock_exam_server.formats.models import Answer, Question, Quiz, ReportedQuestion, Session
from mock_exam_server.formats.session import create_session_from_quiz
from mock_exam_server.storage import Dataset, Storage
from mock_exam_server.web.markdown_render import render_markdown, render_markdown_inline

WEB_DIR = Path(__file__).parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

MC_OPTION_LINE_PATTERN = re.compile(r"^([A-I])\. (.*)$")


class AnswerUpdatePayload(BaseModel):
    answer_id: str
    answer_text: str | None = None
    selected: list[str] = Field(default_factory=list)
    guessed: bool = False
    reported_reason: str | None = None
    reported_comment: str | None = None


class SessionSavePayload(BaseModel):
    answers: list[AnswerUpdatePayload] = Field(default_factory=list)
    duration_s: int | None = None
    overtime_s: int | None = None


@dataclass
class QuizRowView:
    quiz: Quiz
    folder: str
    status_code: str  # "new", "in_progress", "awaiting", "reviewed"
    status_label: str
    latest_session_id: str | None = None
    score_pct: int | None = None
    points_text: str | None = None


@dataclass
class AppState:
    config_path: Path
    cache_dir: Path
    config: Config
    storage: Storage | None = None
    analytics: AnalyticsData | None = None


def split_mc_question_copy(question_copy_md: str) -> tuple[str, list[tuple[str, str]]]:
    """Split question body and options ('A. ...') from Answer.question_copy_md."""
    lines = question_copy_md.split("\n")
    idx = len(lines) - 1

    while idx >= 0 and lines[idx].strip() == "":
        idx -= 1

    opts_rev: list[tuple[str, str]] = []
    while idx >= 0:
        match = MC_OPTION_LINE_PATTERN.match(lines[idx])
        if not match:
            break
        opts_rev.append((match.group(1), match.group(2)))
        idx -= 1

    if not opts_rev:
        return question_copy_md, []

    options = list(reversed(opts_rev))
    question_lines = lines[: idx + 1]
    while question_lines and question_lines[-1].strip() == "":
        question_lines.pop()
    return "\n".join(question_lines), options


def _quiz_subfolder(quiz: Quiz, data_dir: Path) -> str:
    """Determine the relative subfolder beneath quizzes/ (or legacy quizze/)."""
    if quiz.path is None:
        return ""
    for root_name in ("quizzes", "quizze"):
        quiz_root = data_dir / root_name
        try:
            rel = quiz.path.parent.relative_to(quiz_root)
            text = rel.as_posix()
            return "" if text == "." else text
        except ValueError:
            continue
    return ""


def _find_question(dataset: Dataset, question_id: str) -> Question | None:
    for quiz in dataset.quizzes.values():
        for question in quiz.questions:
            if question.question_id == question_id:
                return question
    return None


def _prepare_mc_options_for_display(
    session_id: str,
    answer: Answer,
    dataset: Dataset,
    allow_shuffle: bool = True,
) -> tuple[str, list[tuple[str, str]]]:
    """Return (question_md, [(orig_letter, text), ...]) deterministically shuffled per session."""
    question_md, options = split_mc_question_copy(answer.question_copy_md)
    if not allow_shuffle or len(options) <= 1:
        return question_md, options

    orig_question = _find_question(dataset, answer.question_id)
    should_shuffle = orig_question.shuffle if orig_question is not None else True
    if not should_shuffle:
        return question_md, options

    shuffled = list(options)
    rng = random.Random(f"{session_id}:{answer.answer_id}")
    rng.shuffle(shuffled)
    return question_md, shuffled


def _collect_weak_question_ids(dataset: Dataset) -> set[str]:
    """Find question IDs that were incorrect or scored <50% in any submitted session."""
    weak: set[str] = set()
    for session in dataset.sessions.values():
        if session.status != "submitted":
            continue
        rev = dataset.reviews.get(session.session_id)
        for answer in session.answers:
            if answer.type == "mc" and answer.result == "incorrect":
                weak.add(answer.question_id)
            elif answer.type != "mc" and rev is not None:
                entry = rev.entries.get(answer.answer_id)
                if (
                    entry is not None
                    and entry.points is not None
                    and answer.max_points > 0
                    and (entry.points / answer.max_points) < 0.5
                ):
                    weak.add(answer.question_id)
    return weak


def _apply_payload_to_session(session: Session, payload: SessionSavePayload) -> None:
    """Apply in-flight browser answers and timers to the Session object."""
    answer_map = {a.answer_id: a for a in session.answers}
    new_reports: list[ReportedQuestion] = []

    for item in payload.answers:
        answer = answer_map.get(item.answer_id)
        if answer is None:
            continue
        if answer.type == "mc":
            clean = [letter.strip().upper() for letter in item.selected if letter.strip()]
            # Preserve canonical option order A..I
            answer.selected = sorted(dict.fromkeys(clean))
            answer.guessed = bool(item.guessed)
        else:
            text = item.answer_text if item.answer_text is not None else ""
            answer.answer_text = text if text.strip() != "" else None

        comment = (item.reported_comment or "").strip()
        reason = (item.reported_reason or "").strip() or None
        if comment:
            new_reports.append(
                ReportedQuestion(question_id=answer.question_id, reason=reason, comment=comment)
            )

    session.reported = new_reports
    if payload.duration_s is not None and payload.duration_s >= 0:
        session.duration_s = int(payload.duration_s)
    if payload.overtime_s is not None and payload.overtime_s > 0:
        session.overtime_s = int(payload.overtime_s)
    elif payload.overtime_s == 0:
        session.overtime_s = None


def _grade_mc_answers(session: Session) -> None:
    """Auto-grade all MC answers deterministically (exact match required for multi-select)."""
    for answer in session.answers:
        if answer.type != "mc":
            continue
        if answer.correct and sorted(answer.selected) == sorted(answer.correct):
            answer.result = "correct"
        else:
            answer.result = "incorrect"


def _llm_review_prompt(session_id: str) -> str:
    return (
        f"Read sessions/{session_id}.md, error-types.md, and FORMAT.md. "
        "Grade all free-text and answered flashcard responses strictly against the reference solution "
        "and grading rubric (exam standard: deduct points if key justifications or citations are missing). "
        "Assign only error types from error-types.md; put suggestions for new ones under '## Suggested Error Types'. "
        "Under '## Recommendations', provide 2-5 actionable next study steps with tags in backticks. "
        f"Write the review in exact 'exam: review' format (FORMAT.md) to reviews/{session_id}.md."
    )


def _llm_next_quiz_prompt() -> str:
    return (
        "Read analytics.md and FORMAT.md. Create a targeted mock quiz (exam: quiz, format: 1) "
        "that drills my top 3 error types and weakest tags, and addresses the open recommendations. "
        "Save it to quizzes/targeted-01.md."
    )


def create_app(
    config_path: Path | None = None,
    cache_dir: Path | None = None,
) -> FastAPI:
    """Create the configured FastAPI application (also usable directly in tests)."""
    eff_config_path = config_path or default_config_path()
    eff_cache_dir = cache_dir or default_cache_dir()
    cfg = load_config(eff_config_path)

    state = AppState(
        config_path=eff_config_path,
        cache_dir=eff_cache_dir,
        config=cfg,
    )

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["md"] = render_markdown
    templates.env.filters["md_inline"] = render_markdown_inline
    templates.env.filters["num"] = format_number
    templates.env.filters["pct"] = lambda v: "–" if v is None else f"{round(v * 100)}%"

    app = FastAPI(title="Markdown Mock Exam Server", version=__version__)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.state.app_state = state

    def _ensure_storage(force: bool = False) -> tuple[Storage, Dataset, AnalyticsData] | None:
        if state.config.data_dir is None:
            return None
        if (
            state.storage is None
            or state.storage.data_dir != state.config.data_dir
        ):
            state.storage = Storage(
                data_dir=state.config.data_dir,
                cache_dir=state.cache_dir,
                timezone=state.config.timezone,
            )
            force = True
        dataset = state.storage.load_all(force=force)
        analytics = compute_analytics(dataset)
        state.storage.write_analytics_if_changed(write_analytics_md(analytics))
        state.analytics = analytics
        return state.storage, dataset, analytics

    @app.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request, notice: str | None = None) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "setup.html",
            {
                "config": state.config,
                "config_path": state.config_path,
                "notice": notice,
                "error": None,
                "active": "setup",
            },
        )

    @app.post("/setup", response_class=HTMLResponse)
    def setup_save(
        request: Request,
        data_dir: str = Form(...),
        port: int = Form(DEFAULT_PORT),
        timezone: str = Form(DEFAULT_TIMEZONE),
    ) -> Any:
        path_text = data_dir.strip()
        if not path_text:
            return templates.TemplateResponse(
                request,
                "setup.html",
                {
                    "config": state.config,
                    "config_path": state.config_path,
                    "notice": None,
                    "error": "Please provide a valid path for the data folder.",
                    "active": "setup",
                },
                status_code=400,
            )

        target = Path(path_text).expanduser()
        try:
            initialize_data_dir(target)
        except OSError as exc:
            return templates.TemplateResponse(
                request,
                "setup.html",
                {
                    "config": state.config,
                    "config_path": state.config_path,
                    "notice": None,
                    "error": f"Could not create directory: {exc}",
                    "active": "setup",
                },
                status_code=400,
            )

        state.config = Config(
            data_dir=target,
            port=port if 1 <= port <= 65535 else DEFAULT_PORT,
            timezone=timezone.strip() or DEFAULT_TIMEZONE,
        )
        save_config(state.config, state.config_path)
        state.storage = None
        _ensure_storage(force=True)
        return RedirectResponse(url="/?notice=Data+folder+configured", status_code=303)

    @app.get("/", response_class=HTMLResponse)
    def home_page(
        request: Request,
        notice: str | None = None,
        folder: str | None = None,
    ) -> Any:
        bundle = _ensure_storage(force=False)
        if bundle is None:
            return RedirectResponse(url="/setup", status_code=303)
        storage, dataset, analytics = bundle

        active_folder = (folder or "").strip()

        all_quiz_rows: list[QuizRowView] = []
        all_folders: set[str] = set()
        all_tags: set[str] = set()
        total_question_pool = 0
        for quiz in sorted(dataset.quizzes.values(), key=lambda q: q.title.lower()):
            rel_folder = _quiz_subfolder(quiz, storage.data_dir)
            if rel_folder:
                all_folders.add(rel_folder)

            matching = [s for s in dataset.sessions.values() if s.quiz_id == quiz.quiz_id]
            if not matching:
                row = QuizRowView(
                    quiz=quiz, folder=rel_folder, status_code="new", status_label="New"
                )
            else:
                latest = matching[0]
                if latest.status == "in_progress":
                    row = QuizRowView(
                        quiz=quiz,
                        folder=rel_folder,
                        status_code="in_progress",
                        status_label="In Progress",
                        latest_session_id=latest.session_id,
                    )
                elif is_session_reviewed(latest, dataset.reviews):
                    rev = dataset.reviews.get(latest.session_id)
                    earned, mx, score = compute_session_points(latest, rev)
                    row = QuizRowView(
                        quiz=quiz,
                        folder=rel_folder,
                        status_code="reviewed",
                        status_label="Reviewed",
                        latest_session_id=latest.session_id,
                        score_pct=round(score * 100) if score is not None else None,
                        points_text=f"{format_number(earned)} / {format_number(mx)} pts",
                    )
                else:
                    row = QuizRowView(
                        quiz=quiz,
                        folder=rel_folder,
                        status_code="awaiting",
                        status_label="Awaiting Review",
                        latest_session_id=latest.session_id,
                    )

            all_quiz_rows.append(row)
            total_question_pool += len(quiz.questions)
            all_tags.update(quiz.tags)
            for q in quiz.questions:
                all_tags.update(q.tags)

        if active_folder:
            quiz_rows = [
                r
                for r in all_quiz_rows
                if r.folder == active_folder or r.folder.startswith(f"{active_folder}/")
            ]
        else:
            quiz_rows = all_quiz_rows

        latest_review = None
        if dataset.reviews:
            latest_review = sorted(
                dataset.reviews.values(),
                key=lambda r: (r.date, r.session_id),
                reverse=True,
            )[0]

        awaiting = [
            {
                "session": s,
                "filename": f"sessions/{s.session_id}.md",
                "prompt": _llm_review_prompt(s.session_id),
            }
            for s in analytics.unreviewed_sessions
        ]

        open_sessions = [
            s for s in dataset.sessions.values() if s.status == "in_progress"
        ]
        weak_count = len(_collect_weak_question_ids(dataset))

        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "active": "home",
                "config": state.config,
                "notice": notice,
                "quiz_rows": quiz_rows,
                "all_folders": sorted(all_folders),
                "active_folder": active_folder,
                "all_tags": sorted(all_tags),
                "total_question_pool": total_question_pool,
                "weak_count": weak_count,
                "latest_review": latest_review,
                "awaiting": awaiting,
                "open_sessions": open_sessions,
                "recent_sessions": list(dataset.sessions.values())[:8],
                "reviews": dataset.reviews,
                "issues": analytics.issues,
                "analytics": analytics,
            },
        )

    @app.post("/reload")
    def reload_folder(request: Request) -> RedirectResponse:
        if state.config.data_dir is None:
            return RedirectResponse(url="/setup", status_code=303)
        _ensure_storage(force=True)
        referer = request.headers.get("referer", "/")
        target = referer if referer.startswith(("http://127.0.0.1", "http://localhost", "/")) else "/"
        return RedirectResponse(url=target, status_code=303)

    @app.post("/quiz/{quiz_id}/start")
    def start_quiz(quiz_id: str) -> RedirectResponse:
        bundle = _ensure_storage(force=False)
        if bundle is None:
            return RedirectResponse(url="/setup", status_code=303)
        storage, dataset, _ = bundle
        quiz = dataset.quizzes.get(quiz_id)
        if quiz is None:
            raise HTTPException(status_code=404, detail=f"Quiz '{quiz_id}' not found.")

        session_id = storage.generate_session_id(quiz.quiz_id)
        session = create_session_from_quiz(
            quiz=quiz,
            session_id=session_id,
            started_at=current_time_iso(state.config.timezone),
            mode="exam",
            app_version=__version__,
        )
        storage.save_session_file(session, is_new=True)
        return RedirectResponse(url=f"/session/{session.session_id}", status_code=303)

    @app.post("/custom/start")
    def start_custom_exam(
        quiz_ids: list[str] = Form(default=[]),
        folders: list[str] = Form(default=[]),
        tags: list[str] = Form(default=[]),
        types: list[str] = Form(default=[]),
        count: int = Form(default=10),
        time_min: str = Form(default=""),
        weak_only: str | None = Form(default=None),
    ) -> RedirectResponse:
        """Assemble a custom mixed mock exam from the question pool."""
        bundle = _ensure_storage(force=False)
        if bundle is None:
            return RedirectResponse(url="/setup", status_code=303)
        storage, dataset, _ = bundle

        allowed_types = set(types) if types else {"mc", "free", "card"}
        selected_tags = {t.strip() for t in tags if t.strip()}
        selected_quizzes = {q.strip() for q in quiz_ids if q.strip()}
        selected_folders = {f.strip() for f in folders if f.strip()}
        only_weak = bool(weak_only)
        weak_ids = _collect_weak_question_ids(dataset) if only_weak else set()

        candidates: list[Question] = []
        for quiz in dataset.quizzes.values():
            if selected_quizzes and quiz.quiz_id not in selected_quizzes:
                continue
            if selected_folders:
                rel_folder = _quiz_subfolder(quiz, storage.data_dir)
                if not any(
                    rel_folder == f or rel_folder.startswith(f"{f}/") for f in selected_folders
                ):
                    continue
            for question in quiz.questions:
                if question.type not in allowed_types:
                    continue
                if selected_tags and not (selected_tags & set(question.tags)):
                    continue
                if only_weak and question.question_id not in weak_ids:
                    continue
                candidates.append(question)

        if not candidates:
            msg = quote("No questions matched your filter selection.")
            return RedirectResponse(url=f"/?notice={msg}", status_code=303)

        random.shuffle(candidates)
        limit = max(1, min(count, len(candidates)))
        chosen = candidates[:limit]

        time_limit: int | None = None
        if time_min.strip():
            try:
                tm = int(time_min.strip())
                if tm > 0:
                    time_limit = tm
            except ValueError:
                time_limit = None

        virtual_quiz_id = "review-weak" if only_weak else "custom"
        title_parts: list[str] = ["Weak Questions Review" if only_weak else "Custom Exam"]
        if selected_tags:
            title_parts.append(", ".join(sorted(selected_tags)[:3]))
        title_parts.append(f"{len(chosen)} questions")

        virtual_quiz = Quiz(
            quiz_id=virtual_quiz_id,
            title=" – ".join(title_parts),
            questions=chosen,
            time_min=time_limit,
        )
        session_id = storage.generate_session_id(virtual_quiz_id)
        session = create_session_from_quiz(
            quiz=virtual_quiz,
            session_id=session_id,
            started_at=current_time_iso(state.config.timezone),
            mode="exam",
            app_version=__version__,
        )
        storage.save_session_file(session, is_new=True)
        return RedirectResponse(url=f"/session/{session.session_id}", status_code=303)

    @app.get("/session/{session_id}", response_class=HTMLResponse)
    def view_session(request: Request, session_id: str) -> Any:
        bundle = _ensure_storage(force=False)
        if bundle is None:
            return RedirectResponse(url="/setup", status_code=303)
        _, dataset, _ = bundle
        session = dataset.sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")

        reported_map = {r.question_id: r for r in session.reported}

        if session.status == "in_progress":
            question_views: list[dict[str, Any]] = []
            for idx, answer in enumerate(session.answers, start=1):
                if answer.type == "mc":
                    q_md, options = _prepare_mc_options_for_display(
                        session.session_id, answer, dataset, allow_shuffle=True
                    )
                else:
                    q_md, options = answer.question_copy_md, []

                question_views.append(
                    {
                        "num": idx,
                        "answer": answer,
                        "question_md": q_md,
                        "options": options,
                        "is_multi": answer.type == "mc" and len(answer.correct) > 1,
                        "reported": reported_map.get(answer.question_id),
                    }
                )

            return templates.TemplateResponse(
                request,
                "exam.html",
                {
                    "active": "exam",
                    "session": session,
                    "question_views": question_views,
                    "draft_restored": session_id in dataset.restored_drafts,
                },
            )

        # Submitted session -> read-only result & review view
        review = dataset.reviews.get(session_id)
        earned, max_points, score = compute_session_points(session, review)
        mc_answers = [a for a in session.answers if a.type == "mc"]
        mc_correct = sum(1 for a in mc_answers if a.result == "correct")

        answer_views: list[dict[str, Any]] = []
        for idx, answer in enumerate(session.answers, start=1):
            orig_question = _find_question(dataset, answer.question_id)
            if answer.type == "mc":
                q_md, options = split_mc_question_copy(answer.question_copy_md)
            else:
                q_md, options = answer.question_copy_md, []

            entry = review.entries.get(answer.answer_id) if review else None
            et_badges: list[dict[str, Any]] = []
            if entry is not None:
                for et in entry.error_types:
                    cat_entry = dataset.catalog.get(et)
                    et_badges.append(
                        {
                            "slug": et,
                            "description": (
                                cat_entry.description
                                if cat_entry is not None
                                else "not in catalog"
                            ),
                            "category": cat_entry.category if cat_entry else "Unknown",
                            "in_catalog": cat_entry is not None,
                        }
                    )

            answer_views.append(
                {
                    "num": idx,
                    "answer": answer,
                    "question_md": q_md,
                    "options": options,
                    "explanation_md": orig_question.explanation_md if orig_question else None,
                    "entry": entry,
                    "et_badges": et_badges,
                    "reported": reported_map.get(answer.question_id),
                }
            )

        return templates.TemplateResponse(
            request,
            "result.html",
            {
                "active": "result",
                "session": session,
                "review": review,
                "needs_review": needs_llm_review(session),
                "earned": earned,
                "max_points": max_points,
                "score": score,
                "mc_total": len(mc_answers),
                "mc_correct": mc_correct,
                "answer_views": answer_views,
                "filename": f"sessions/{session.session_id}.md",
                "llm_prompt": _llm_review_prompt(session.session_id),
            },
        )

    @app.post("/api/session/{session_id}/draft")
    def save_draft_api(session_id: str, payload: SessionSavePayload) -> JSONResponse:
        """Fast 2s autosave to local cache (avoids cloud-sync churn)."""
        bundle = _ensure_storage(force=False)
        if bundle is None:
            raise HTTPException(status_code=400, detail="Data folder is not configured.")
        storage, dataset, _ = bundle
        session = dataset.sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        if session.status != "in_progress":
            raise HTTPException(
                status_code=409,
                detail="Submitted sessions are read-only and cannot be modified.",
            )

        _apply_payload_to_session(session, payload)
        storage.save_draft_local(session)
        return JSONResponse(
            {
                "ok": True,
                "mode": "local",
                "session_id": session.session_id,
                "saved_at": dt.datetime.now().strftime("%H:%M:%S"),
            }
        )

    @app.post("/api/session/{session_id}/save")
    def save_session_api(session_id: str, payload: SessionSavePayload) -> JSONResponse:
        """Atomic write to sessions/ with external-modification conflict protection."""
        bundle = _ensure_storage(force=False)
        if bundle is None:
            raise HTTPException(status_code=400, detail="Data folder is not configured.")
        storage, dataset, _ = bundle
        session = dataset.sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        if session.status != "in_progress":
            raise HTTPException(
                status_code=409,
                detail="Submitted sessions are read-only and cannot be modified.",
            )

        _apply_payload_to_session(session, payload)
        result = storage.save_session_file(session, is_new=False)
        if not result.conflict:
            storage.delete_draft_local(session_id)

        return JSONResponse(
            {
                "ok": True,
                "mode": "disk",
                "session_id": result.session.session_id,
                "conflict": result.conflict,
                "warning": result.warning,
                "saved_at": dt.datetime.now().strftime("%H:%M:%S"),
            }
        )

    @app.post("/api/session/{session_id}/submit")
    def submit_session_api(session_id: str, payload: SessionSavePayload) -> JSONResponse:
        """Submit an exam, auto-grade MC answers, and write atomically to sessions/."""
        bundle = _ensure_storage(force=False)
        if bundle is None:
            raise HTTPException(status_code=400, detail="Data folder is not configured.")
        storage, dataset, _ = bundle
        session = dataset.sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        if session.status != "in_progress":
            raise HTTPException(
                status_code=409,
                detail="This session has already been submitted.",
            )

        _apply_payload_to_session(session, payload)
        _grade_mc_answers(session)
        session.status = "submitted"
        session.submitted_at = current_time_iso(state.config.timezone)

        result = storage.save_session_file(session, is_new=False)
        storage.delete_draft_local(session_id)

        analytics = compute_analytics(storage.dataset)
        storage.write_analytics_if_changed(write_analytics_md(analytics))
        state.analytics = analytics

        return JSONResponse(
            {
                "ok": True,
                "session_id": result.session.session_id,
                "conflict": result.conflict,
                "warning": result.warning,
                "redirect": f"/session/{result.session.session_id}",
            }
        )

    @app.get("/analytics", response_class=HTMLResponse)
    def analytics_page(request: Request) -> Any:
        bundle = _ensure_storage(force=False)
        if bundle is None:
            return RedirectResponse(url="/setup", status_code=303)
        _, _, analytics = bundle
        return templates.TemplateResponse(
            request,
            "analytics.html",
            {
                "active": "analytics",
                "analytics": analytics,
                "llm_quiz_prompt": _llm_next_quiz_prompt(),
            },
        )

    return app
