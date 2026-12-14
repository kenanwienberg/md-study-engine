"""Konfiguration (config.toml), Plattform-Ordner und Datenordner-Initialisierung."""

from __future__ import annotations

import datetime as dt
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from platformdirs import user_cache_dir, user_config_dir

from lernapp.formate.fehlertypen import schreibe_startkatalog

STANDARD_PORT = 8765
STANDARD_ZEITZONE = "Europe/Berlin"


@dataclass
class Config:
    """App-Konfiguration aus config.toml (FA-03)."""

    datenordner: Path | None = None
    port: int = STANDARD_PORT
    zeitzone: str = STANDARD_ZEITZONE


def standard_config_pfad() -> Path:
    """Liefert den plattformgerechten Pfad fuer config.toml (FA-03, NFA-01)."""
    env_pfad = os.environ.get("LERNAPP_CONFIG")
    if env_pfad:
        return Path(env_pfad).expanduser()
    return Path(user_config_dir("lernapp")) / "config.toml"


def standard_cache_ordner() -> Path:
    """Liefert den Cache-Ordner ausserhalb von Google Drive (Abschnitt 7 & 15.2)."""
    env_pfad = os.environ.get("LERNAPP_CACHE_DIR")
    if env_pfad:
        return Path(env_pfad).expanduser()
    return Path(user_cache_dir("lernapp"))


def lade_config(pfad: Path | None = None) -> Config:
    """Liest config.toml ein oder gibt Standardwerte zurueck, falls sie fehlt."""
    ziel = pfad or standard_config_pfad()
    if not ziel.is_file():
        return Config()

    daten = tomllib.loads(ziel.read_text(encoding="utf-8"))
    datenordner_raw = daten.get("datenordner")
    datenordner = Path(datenordner_raw).expanduser() if datenordner_raw else None

    port_raw = daten.get("port", STANDARD_PORT)
    port = int(port_raw) if isinstance(port_raw, int) and 1 <= port_raw <= 65535 else STANDARD_PORT

    zeitzone = str(daten.get("zeitzone", STANDARD_ZEITZONE)).strip() or STANDARD_ZEITZONE
    return Config(datenordner=datenordner, port=port, zeitzone=zeitzone)


def _toml_string(wert: str) -> str:
    escaped = wert.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def speichere_config(config: Config, pfad: Path | None = None) -> Path:
    """Speichert config.toml in UTF-8/LF."""
    ziel = pfad or standard_config_pfad()
    ziel.parent.mkdir(parents=True, exist_ok=True)

    zeilen: list[str] = []
    if config.datenordner is not None:
        zeilen.append(f"datenordner = {_toml_string(str(config.datenordner))}")
    zeilen.append(f"port = {config.port}")
    zeilen.append(f"zeitzone = {_toml_string(config.zeitzone)}")
    inhalt = "\n".join(zeilen) + "\n"

    tmp = ziel.with_name(f".{ziel.name}.{os.getpid()}.tmp")
    tmp.write_text(inhalt, encoding="utf-8", newline="\n")
    os.replace(tmp, ziel)
    return ziel


def _suche_format_md_vorlage() -> Path | None:
    """Sucht FORMAT.md im Repository-Root relativ zum Paket."""
    kandidat = Path(__file__).resolve().parents[2] / "FORMAT.md"
    return kandidat if kandidat.is_file() else None


def initialisiere_datenordner(datenordner: Path) -> None:
    """Legt quizze/, sitzungen/, bewertungen/, fehlertypen.md und FORMAT.md an (FA-04).

    Bestehende Dateien werden niemals ueberschrieben.
    """
    datenordner.mkdir(parents=True, exist_ok=True)
    for unterordner in ("quizze", "sitzungen", "bewertungen"):
        (datenordner / unterordner).mkdir(exist_ok=True)

    schreibe_startkatalog(datenordner / "fehlertypen.md")

    format_ziel = datenordner / "FORMAT.md"
    if not format_ziel.exists():
        vorlage = _suche_format_md_vorlage()
        if vorlage is not None:
            format_ziel.write_text(
                vorlage.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
            )


def aktuelle_zeit(zeitzone: str = STANDARD_ZEITZONE) -> dt.datetime:
    """Liefert die aktuelle Zeit mit Zeitzonen-Offset (NFA-08)."""
    try:
        tz = ZoneInfo(zeitzone)
        return dt.datetime.now(tz).replace(microsecond=0)
    except ZoneInfoNotFoundError:
        return dt.datetime.now().astimezone().replace(microsecond=0)


def aktuelle_zeit_iso(zeitzone: str = STANDARD_ZEITZONE) -> str:
    """Liefert die aktuelle Zeit als ISO-8601-String mit Offset."""
    return aktuelle_zeit(zeitzone).isoformat()
