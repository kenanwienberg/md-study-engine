"""Configuration (config.toml), platform directories, and data-folder initialization."""

from __future__ import annotations

import datetime as dt
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from platformdirs import user_cache_dir, user_config_dir

from mock_exam_server.formats.error_types import write_starter_catalog

DEFAULT_PORT = 8765
DEFAULT_TIMEZONE = "local"


@dataclass
class Config:
    """Application configuration loaded from config.toml."""

    data_dir: Path | None = None
    port: int = DEFAULT_PORT
    timezone: str = DEFAULT_TIMEZONE


def default_config_path() -> Path:
    """Return the platform-appropriate path for config.toml."""
    env_path = os.environ.get("MOCK_EXAM_CONFIG") or os.environ.get("LERNAPP_CONFIG")
    if env_path:
        return Path(env_path).expanduser()
    primary = Path(user_config_dir("md-study-engine")) / "config.toml"
    if primary.is_file():
        return primary
    for legacy_app in ("markdown-mock-exam-server", "lernapp"):
        legacy = Path(user_config_dir(legacy_app)) / "config.toml"
        if legacy.is_file():
            return legacy
    return primary


def default_cache_dir() -> Path:
    """Return the local draft-cache directory outside cloud-synced folders."""
    env_path = os.environ.get("MOCK_EXAM_CACHE_DIR") or os.environ.get("LERNAPP_CACHE_DIR")
    if env_path:
        return Path(env_path).expanduser()
    return Path(user_cache_dir("md-study-engine"))


def load_config(path: Path | None = None) -> Config:
    """Read config.toml or return defaults if it does not exist."""
    target = path or default_config_path()
    if not target.is_file():
        return Config()

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    data_dir_raw = data.get("data_dir") or data.get("datenordner")
    data_dir = Path(data_dir_raw).expanduser() if data_dir_raw else None

    port_raw = data.get("port", DEFAULT_PORT)
    port = int(port_raw) if isinstance(port_raw, int) and 1 <= port_raw <= 65535 else DEFAULT_PORT

    tz_raw = data.get("timezone") if "timezone" in data else data.get("zeitzone", DEFAULT_TIMEZONE)
    timezone = str(tz_raw).strip() or DEFAULT_TIMEZONE
    return Config(data_dir=data_dir, port=port, timezone=timezone)


def _toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def save_config(config: Config, path: Path | None = None) -> Path:
    """Persist config.toml atomically in UTF-8/LF."""
    target = path or default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = []
    if config.data_dir is not None:
        lines.append(f"data_dir = {_toml_string(str(config.data_dir))}")
    lines.append(f"port = {config.port}")
    lines.append(f"timezone = {_toml_string(config.timezone)}")
    content = "\n".join(lines) + "\n"

    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    return target


def _find_format_md_template() -> Path | None:
    """Locate FORMAT.md in the repository root relative to this package."""
    candidate = Path(__file__).resolve().parents[2] / "FORMAT.md"
    return candidate if candidate.is_file() else None


def is_legacy_layout(data_dir: Path) -> bool:
    """Return True if data_dir uses the legacy German folder layout."""
    return (data_dir / "quizze").is_dir() and not (data_dir / "quizzes").is_dir()


def initialize_data_dir(data_dir: Path) -> None:
    """Create quizzes/, sessions/, reviews/, error-types.md, and FORMAT.md (never overwriting)."""
    data_dir.mkdir(parents=True, exist_ok=True)

    if is_legacy_layout(data_dir):
        for subdir in ("quizze", "sitzungen", "bewertungen"):
            (data_dir / subdir).mkdir(exist_ok=True)
        return

    for subdir in ("quizzes", "sessions", "reviews"):
        (data_dir / subdir).mkdir(exist_ok=True)

    write_starter_catalog(data_dir / "error-types.md")

    format_target = data_dir / "FORMAT.md"
    if not format_target.exists():
        template = _find_format_md_template()
        if template is not None:
            format_target.write_text(
                template.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
            )


def current_time(timezone: str = DEFAULT_TIMEZONE) -> dt.datetime:
    """Return the current timezone-aware time without microseconds."""
    tz_name = (timezone or "").strip()
    if not tz_name or tz_name.lower() == "local":
        return dt.datetime.now().astimezone().replace(microsecond=0)
    try:
        tz = ZoneInfo(tz_name)
        return dt.datetime.now(tz).replace(microsecond=0)
    except ZoneInfoNotFoundError:
        return dt.datetime.now().astimezone().replace(microsecond=0)


def current_time_iso(timezone: str = DEFAULT_TIMEZONE) -> str:
    """Return the current time as an ISO-8601 string with UTC offset."""
    return current_time(timezone).isoformat()
