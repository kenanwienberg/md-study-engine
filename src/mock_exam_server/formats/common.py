"""Shared helper functions for YAML frontmatter, sections, and properties."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ID_PATTERN = re.compile(r"^[a-z0-9-]+$")
FENCE_PATTERN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PROPERTY_STRICT_PATTERN = re.compile(r"^- ([a-zA-Z0-9_-]+):\s*(.*)$")
PROPERTY_TOLERANT_PATTERN = re.compile(r"^- ([^:]+?):\s*(.*)$")

LEGACY_DOC_TYPE_MAP = {
    "sitzung": "session",
    "bewertung": "review",
    "fehlertypen": "error_types",
    "auswertung": "analytics",
}


@dataclass(frozen=True)
class FormatError:
    """A parser or validation error with optional source location."""

    message: str
    path: Path | None = None
    line: int | None = None
    question_id: str | None = None

    def __str__(self) -> str:
        parts: list[str] = []
        if self.path is not None:
            loc = str(self.path)
            if self.line is not None:
                loc = f"{loc}:{self.line}"
            parts.append(loc)
        elif self.line is not None:
            parts.append(f"Line {self.line}")
        if self.question_id:
            parts.append(f"[{self.question_id}]")
        prefix = " ".join(parts)
        return f"{prefix}: {self.message}" if prefix else self.message


class FormatException(Exception):
    """Raised when a Markdown file contains one or more format errors."""

    def __init__(self, errors: list[FormatError]) -> None:
        self.errors = errors
        super().__init__("\n".join(str(e) for e in errors))


@dataclass
class Subsection:
    """A level-3 section (### Title) with its raw lines."""

    heading: str
    line: int
    lines: list[tuple[int, str]] = field(default_factory=list)

    def content(self) -> str:
        """Return body content without leading or trailing blank lines."""
        raw = [text for _, text in self.lines]
        while raw and raw[0].strip() == "":
            raw.pop(0)
        while raw and raw[-1].strip() == "":
            raw.pop()
        return "\n".join(raw)


@dataclass
class Section:
    """A level-2 section (## Title) with header lines and subsections."""

    heading: str
    line: int
    header_lines: list[tuple[int, str]] = field(default_factory=list)
    subsections: list[Subsection] = field(default_factory=list)


def normalize_text(text: str) -> str:
    """Strip UTF-8 BOM and normalize line endings to LF."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_frontmatter(
    text: str, path: Path | None = None
) -> tuple[dict[str, Any], list[tuple[int, str]]]:
    """Parse YAML frontmatter and return (dict, [(line_no, line), ...])."""
    norm = normalize_text(text)
    lines = norm.split("\n")
    if not lines or lines[0].strip() != "---":
        raise FormatException(
            [FormatError("Missing frontmatter (file must start with '---').", path, 1)]
        )

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break

    if end_idx is None:
        raise FormatException(
            [FormatError("Unclosed frontmatter (missing closing '---').", path, 1)]
        )

    yaml_text = "\n".join(lines[1:end_idx])
    try:
        data = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        line = 2
        if hasattr(exc, "problem_mark") and exc.problem_mark is not None:
            line = exc.problem_mark.line + 2
        raise FormatException(
            [FormatError(f"Invalid YAML in frontmatter: {exc}", path, line)]
        ) from exc

    if not isinstance(data, dict):
        raise FormatException(
            [FormatError("Frontmatter must be a YAML mapping (key: value).", path, 2)]
        )

    body = [(i + 1, lines[i]) for i in range(end_idx + 1, len(lines))]
    return data, body


def detect_document_type(text: str) -> str | None:
    """Return canonical document type from 'exam:' (or legacy 'lernapp:') frontmatter, or None."""
    try:
        fm, _ = parse_frontmatter(text)
    except FormatException:
        return None
    value = fm.get("exam")
    if value is None:
        value = fm.get("lernapp")
    if not isinstance(value, str):
        return None
    raw = value.strip()
    return LEGACY_DOC_TYPE_MAP.get(raw, raw)


def _check_fence_toggle(
    line: str, active_char: str | None, active_len: int
) -> tuple[str | None, int]:
    """Track CommonMark fenced code blocks (``` or ~~~)."""
    if active_char is None:
        match = FENCE_PATTERN.match(line)
        if not match:
            return None, 0
        marker, info = match.group(1), match.group(2)
        if marker[0] == "`" and "`" in info:
            return None, 0
        return marker[0], len(marker)

    close_pattern = re.compile(rf"^ {{0,3}}{re.escape(active_char)}{{{active_len},}}[ \t]*$")
    if close_pattern.match(line):
        return None, 0
    return active_char, active_len


def split_sections(
    body_lines: list[tuple[int, str]],
) -> tuple[list[tuple[int, str]], list[Section]]:
    """Split Markdown lines into preamble and ## / ### sections.

    Headings inside fenced code blocks (``` or ~~~) are ignored.
    """
    preamble: list[tuple[int, str]] = []
    sections: list[Section] = []
    current_h2: Section | None = None
    current_h3: Subsection | None = None

    fence_char: str | None = None
    fence_len = 0

    for line_no, line in body_lines:
        in_fence_before = fence_char is not None
        fence_char, fence_len = _check_fence_toggle(line, fence_char, fence_len)
        in_fence = in_fence_before or (fence_char is not None)

        if not in_fence and line.startswith("### ") and not line.startswith("#### "):
            if current_h2 is None:
                preamble.append((line_no, line))
            else:
                current_h3 = Subsection(
                    heading=line[4:].strip(),
                    line=line_no,
                )
                current_h2.subsections.append(current_h3)
            continue

        if not in_fence and line.startswith("## ") and not line.startswith("### "):
            current_h2 = Section(
                heading=line[3:].strip(),
                line=line_no,
            )
            current_h3 = None
            sections.append(current_h2)
            continue

        if current_h3 is not None:
            current_h3.lines.append((line_no, line))
        elif current_h2 is not None:
            current_h2.header_lines.append((line_no, line))
        else:
            preamble.append((line_no, line))

    return preamble, sections


def strip_inline_decoration(text: str) -> str:
    """Remove surrounding bold or inline-code markers."""
    result = text.strip()
    while True:
        prev = result
        if len(result) >= 4 and result.startswith("**") and result.endswith("**"):
            result = result[2:-2].strip()
        elif len(result) >= 4 and result.startswith("__") and result.endswith("__"):
            result = result[2:-2].strip()
        elif len(result) >= 2 and result.startswith("`") and result.endswith("`"):
            result = result[1:-1].strip()
        if result == prev:
            break
    return result


def parse_property(line: str, tolerant: bool = False) -> tuple[str, str] | None:
    """Parse a '- key: value' property line."""
    if not tolerant:
        match = PROPERTY_STRICT_PATTERN.match(line)
        if not match:
            return None
        return match.group(1).strip(), match.group(2).strip()

    match = PROPERTY_TOLERANT_PATTERN.match(line)
    if not match:
        return None
    key = strip_inline_decoration(match.group(1)).lower()
    if not re.match(r"^[a-z0-9_-]+$", key):
        return None
    return key, match.group(2).strip()


def parse_number(text: str) -> float | None:
    """Parse a number (dot or comma decimal separator), returning None on error."""
    cleaned = text.strip().replace(",", ".")
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val != val:  # NaN
        return None
    return val


def parse_points_value(text: str) -> float | None:
    """Parse point values like '2', '2.5', '2,5', '2/4', or '2.5 / 4'."""
    cleaned = strip_inline_decoration(text)
    if "/" in cleaned:
        parts = cleaned.split("/", 1)
        numerator = parse_number(parts[0])
        denominator = parse_number(parts[1])
        if numerator is None or denominator is None:
            return None
        return numerator
    return parse_number(cleaned)


def format_number(value: float) -> str:
    """Format whole numbers without '.0', otherwise compactly."""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def parse_tags_list(value: Any) -> list[str]:
    """Normalize tags from a YAML list or comma-separated string."""
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, list):
        raw = [str(item) for item in value]
    else:
        raise ValueError("Tags must be a list or string.")
    result: list[str] = []
    for tag in raw:
        cleaned = strip_inline_decoration(tag)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def merge_tags(base: list[str], extra: list[str]) -> list[str]:
    """Merge two tag lists without duplicates while preserving order."""
    result = list(base)
    for tag in extra:
        if tag and tag not in result:
            result.append(tag)
    return result


def value_as_iso_string(value: Any) -> str:
    """Convert a YAML date/datetime or string consistently into an ISO string."""
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return str(value).strip()


def check_format_version(
    fm: dict[str, Any], path: Path | None = None
) -> tuple[int | None, list[FormatError]]:
    """Validate optional frontmatter 'format' field (expected: 1)."""
    if "format" not in fm:
        return None, []
    value = fm["format"]
    if isinstance(value, bool) or not isinstance(value, int) or value != 1:
        return None, [
            FormatError(
                f"Unsupported format version 'format: {value}' (expected: 1).",
                path,
                2,
            )
        ]
    return value, []


def format_yaml_value(value: Any) -> str:
    """Format a simple YAML scalar cleanly and deterministically."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format_number(value)
    text = str(value)
    if text == "":
        return '""'
    needs_quotes = (
        text.startswith((" ", "\t", "-", "?", ":", "[", "]", "{", "}", "#", "&", "*", "!", "|", ">", "'", '"', "%", "@", "`"))
        or text.endswith((" ", "\t"))
        or ": " in text
        or " #" in text
        or "\n" in text
        or text.lower() in {"true", "false", "null", "yes", "no", "on", "off", "~"}
    )
    if needs_quotes:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text
