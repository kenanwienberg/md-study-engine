"""CLI entry point for Markdown Mock Exam Server (mock-exam start / check)."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

from mock_exam_server import __version__
from mock_exam_server.config import load_config
from mock_exam_server.formats.common import FormatException, detect_document_type
from mock_exam_server.formats.error_types import parse_error_types
from mock_exam_server.formats.models import ErrorTypeCatalog, Quiz, Review, Session
from mock_exam_server.formats.quiz import check_quizzes_uniqueness, parse_quiz
from mock_exam_server.formats.review import parse_review, validate_review
from mock_exam_server.formats.session import parse_session

KNOWN_TYPES = {"quiz", "session", "review", "error_types"}


def _collect_md_files(paths: list[Path]) -> tuple[list[tuple[Path, bool]], list[str]]:
    """Collect .md files to validate.

    Returns pairs of (path, explicitly_provided) plus errors for missing paths.
    """
    files: list[tuple[Path, bool]] = []
    errors: list[str] = []
    seen: set[Path] = set()

    for path in paths:
        if not path.exists():
            errors.append(f"{path}: File or directory not found.")
            continue
        if path.is_file():
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append((path, True))
        elif path.is_dir():
            for child in sorted(path.rglob("*.md")):
                if child.is_file():
                    resolved = child.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        files.append((child, False))

    return files, errors


def _find_sibling_context(
    review_path: Path, session_id: str
) -> tuple[Session | None, ErrorTypeCatalog | None]:
    """Look up matching session and error-types catalog when validating a single review file."""
    base = review_path.parent.parent
    session: Session | None = None
    catalog: ErrorTypeCatalog | None = None

    for folder_name in ("sessions", "sitzungen"):
        session_path = base / folder_name / f"{session_id}.md"
        if session_path.is_file():
            try:
                session = parse_session(session_path.read_text(encoding="utf-8"), path=session_path)
            except FormatException:
                session = None
            break

    for cat_name in ("error-types.md", "fehlertypen.md"):
        catalog_path = base / cat_name
        if catalog_path.is_file():
            try:
                catalog = parse_error_types(
                    catalog_path.read_text(encoding="utf-8"), path=catalog_path
                )
            except FormatException:
                catalog = None
            break

    return session, catalog


def check_paths(paths: list[Path]) -> tuple[int, list[str], list[str]]:
    """Validate Markdown files/directories and return (exit_code, ok_lines, error_lines)."""
    files, path_errors = _collect_md_files(paths)
    ok_lines: list[str] = []
    error_lines: list[str] = list(path_errors)

    parsed_quizzes: list[Quiz] = []
    parsed_sessions: dict[str, Session] = {}
    parsed_reviews: list[tuple[Path, Review]] = []
    catalog: ErrorTypeCatalog | None = None

    # 1. Single-file validation
    for path, explicit in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            error_lines.append(f"{path}: Could not read file ({exc}).")
            continue

        doc_type = detect_document_type(text)
        if doc_type is None:
            if explicit:
                error_lines.append(
                    f"{path}:1: No valid frontmatter ('exam: quiz|session|review|error_types') found."
                )
            continue

        if doc_type == "analytics":
            continue

        if doc_type not in KNOWN_TYPES:
            error_lines.append(f"{path}:2: Unknown document type 'exam: {doc_type}'.")
            continue

        try:
            if doc_type == "quiz":
                quiz = parse_quiz(text, path=path)
                parsed_quizzes.append(quiz)
                ok_lines.append(
                    f"OK [quiz] {path} ({quiz.quiz_id}, {len(quiz.questions)} questions)"
                )
            elif doc_type == "session":
                session = parse_session(text, path=path)
                parsed_sessions[session.session_id] = session
                ok_lines.append(
                    f"OK [session] {path} ({session.session_id}, {len(session.answers)} answers)"
                )
            elif doc_type == "review":
                review = parse_review(text, path=path)
                parsed_reviews.append((path, review))
            elif doc_type == "error_types":
                cat = parse_error_types(text, path=path)
                catalog = cat
                ok_lines.append(f"OK [error_types] {path} ({len(cat)} error types)")
        except FormatException as exc:
            for err in exc.errors:
                error_lines.append(str(err))

    # 2. Cross-file uniqueness check for quizzes
    if len(parsed_quizzes) > 1:
        duplicates = check_quizzes_uniqueness(parsed_quizzes)
        for _, err_list in duplicates.items():
            for err in err_list:
                error_lines.append(str(err))

    # 3. Cross-check reviews against session and error-type catalog
    for path, review in parsed_reviews:
        session = parsed_sessions.get(review.session_id)
        cat = catalog
        if session is None or cat is None:
            sib_session, sib_cat = _find_sibling_context(path, review.session_id)
            session = session or sib_session
            cat = cat or sib_cat

        validated = validate_review(review, session=session, catalog=cat)
        if validated.notices:
            for notice in validated.notices:
                error_lines.append(str(notice))
        else:
            ok_lines.append(
                f"OK [review] {path} ({validated.session_id}, {len(validated.entries)} entries)"
            )

    exit_code = 1 if error_lines else 0
    return exit_code, ok_lines, error_lines


def start_server(
    port_override: int | None = None,
    open_browser: bool = True,
    config_path: Path | None = None,
) -> int:
    """Start the local web server strictly bound to 127.0.0.1."""
    import uvicorn

    from mock_exam_server.web.app import create_app

    cfg = load_config(config_path)
    port = port_override or cfg.port
    url = f"http://127.0.0.1:{port}"
    app = create_app(config_path=config_path)

    if open_browser:
        def _open_browser() -> None:
            time.sleep(0.8)
            webbrowser.open(url)

        threading.Thread(target=_open_browser, daemon=True).start()

    print(f"Markdown Mock Exam Server running locally at {url} (press Ctrl+C to stop)", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mock-exam",
        description="Local-first web server for Markdown-based mock exams, quizzes, and flashcards.",
    )
    parser.add_argument("--version", action="version", version=f"mock-exam {__version__}")
    parser.add_argument("--port", type=int, default=None, help="Port for the local server.")
    parser.add_argument("--config", type=Path, default=None, help="Path to an alternate config.toml.")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the browser automatically on startup.",
    )

    sub = parser.add_subparsers(dest="command")

    p_check = sub.add_parser(
        "check",
        help="Validate quiz, session, review, and error-type Markdown files (exit code 0 = valid).",
    )
    p_check.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="One or more Markdown files or directories.",
    )

    p_start = sub.add_parser(
        "start",
        help="Start the local web server on 127.0.0.1 and open the browser.",
    )
    p_start.add_argument("--port", type=int, default=None, help="Port (default: 8765 or config.toml).")
    p_start.add_argument("--config", type=Path, default=None, help="Path to an alternate config.toml.")
    p_start.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the browser automatically on startup.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "check":
        exit_code, ok_lines, error_lines = check_paths(args.paths)
        for line in ok_lines:
            print(line)
        for line in error_lines:
            print(f"ERROR: {line}", file=sys.stderr)
        if not ok_lines and not error_lines:
            print("No mock-exam Markdown files found.")
        return exit_code

    return start_server(
        port_override=args.port,
        open_browser=not args.no_browser,
        config_path=args.config,
    )


if __name__ == "__main__":
    raise SystemExit(main())
