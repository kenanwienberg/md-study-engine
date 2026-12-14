"""Gemeinsame Hilfsfunktionen fuer Frontmatter, Abschnitte und Eigenschaften."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ID_MUSTER = re.compile(r"^[a-z0-9-]+$")
FENCE_MUSTER = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
EIGENSCHAFT_STRENG_MUSTER = re.compile(r"^- ([a-zA-Z0-9_-]+):\s*(.*)$")
EIGENSCHAFT_TOLERANT_MUSTER = re.compile(r"^- ([^:]+?):\s*(.*)$")


@dataclass(frozen=True)
class FormatFehler:
    """Ein konkreter Parser- oder Validierungsfehler mit Fundstelle."""

    nachricht: str
    pfad: Path | None = None
    zeile: int | None = None
    frage_id: str | None = None

    def __str__(self) -> str:
        teile: list[str] = []
        if self.pfad is not None:
            loc = str(self.pfad)
            if self.zeile is not None:
                loc = f"{loc}:{self.zeile}"
            teile.append(loc)
        elif self.zeile is not None:
            teile.append(f"Zeile {self.zeile}")
        if self.frage_id:
            teile.append(f"[{self.frage_id}]")
        prefix = " ".join(teile)
        return f"{prefix}: {self.nachricht}" if prefix else self.nachricht


class FormatException(Exception):
    """Wird ausgeloest, wenn eine Datei einen oder mehrere Formatfehler hat."""

    def __init__(self, fehler: list[FormatFehler]) -> None:
        self.fehler = fehler
        super().__init__("\n".join(str(f) for f in fehler))


@dataclass
class Unterabschnitt:
    """Ein Ebene-3-Abschnitt (### Titel) mit zugehoerigen Zeilen."""

    ueberschrift: str
    zeile: int
    zeilen: list[tuple[int, str]] = field(default_factory=list)

    def inhalt(self) -> str:
        """Gibt den Inhalt ohne fuehrende/abschliessende Leerzeilen zurueck."""
        roh = [text for _, text in self.zeilen]
        while roh and roh[0].strip() == "":
            roh.pop(0)
        while roh and roh[-1].strip() == "":
            roh.pop()
        return "\n".join(roh)


@dataclass
class Abschnitt:
    """Ein Ebene-2-Abschnitt (## Titel) mit Kopfzeilen und Unterabschnitten."""

    ueberschrift: str
    zeile: int
    kopf_zeilen: list[tuple[int, str]] = field(default_factory=list)
    unterabschnitte: list[Unterabschnitt] = field(default_factory=list)


def normalisiere_text(text: str) -> str:
    """Entfernt UTF-8-BOM und vereinheitlicht Zeilenenden auf LF (NFA-02)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_frontmatter(
    text: str, pfad: Path | None = None
) -> tuple[dict[str, Any], list[tuple[int, str]]]:
    """Parst das YAML-Frontmatter und liefert (dict, [(zeilennr, zeile), ...])."""
    norm = normalisiere_text(text)
    zeilen = norm.split("\n")
    if not zeilen or zeilen[0].strip() != "---":
        raise FormatException(
            [FormatFehler("Frontmatter fehlt (Datei muss mit '---' beginnen).", pfad, 1)]
        )

    ende_idx: int | None = None
    for idx in range(1, len(zeilen)):
        if zeilen[idx].strip() == "---":
            ende_idx = idx
            break

    if ende_idx is None:
        raise FormatException(
            [FormatFehler("Frontmatter nicht geschlossen (fehlendes '---').", pfad, 1)]
        )

    yaml_text = "\n".join(zeilen[1:ende_idx])
    try:
        daten = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        zeile = 2
        if hasattr(exc, "problem_mark") and exc.problem_mark is not None:
            zeile = exc.problem_mark.line + 2
        raise FormatException(
            [FormatFehler(f"Ungueltiges YAML im Frontmatter: {exc}", pfad, zeile)]
        ) from exc

    if not isinstance(daten, dict):
        raise FormatException(
            [FormatFehler("Frontmatter muss eine YAML-Zuordnung (key: value) sein.", pfad, 2)]
        )

    koerper = [(i + 1, zeilen[i]) for i in range(ende_idx + 1, len(zeilen))]
    return daten, koerper


def erkenne_dokumenttyp(text: str) -> str | None:
    """Ermittelt den Wert von 'lernapp:' im Frontmatter oder None."""
    try:
        fm, _ = parse_frontmatter(text)
    except FormatException:
        return None
    wert = fm.get("lernapp")
    return str(wert).strip() if isinstance(wert, str) else None


def _pruefe_fence_wechsel(
    zeile: str, aktiver_char: str | None, aktive_laenge: int
) -> tuple[str | None, int]:
    """Verfolgt Fenced Code Blocks (``` oder ~~~) nach CommonMark-Regeln."""
    if aktiver_char is None:
        match = FENCE_MUSTER.match(zeile)
        if not match:
            return None, 0
        marker, info = match.group(1), match.group(2)
        # Backtick-Fences duerfen keinen Backtick im Info-String enthalten
        if marker[0] == "`" and "`" in info:
            return None, 0
        return marker[0], len(marker)

    # Pruefe auf schliessenden Fence: 0-3 Leerzeichen, >= aktive_laenge Zeichen, nur Spaces danach
    schliess_muster = re.compile(rf"^ {{0,3}}{re.escape(aktiver_char)}{{{aktive_laenge},}}[ \t]*$")
    if schliess_muster.match(zeile):
        return None, 0
    return aktiver_char, aktive_laenge


def zerlege_abschnitte(
    koerper_zeilen: list[tuple[int, str]],
) -> tuple[list[tuple[int, str]], list[Abschnitt]]:
    """Zerlegt Markdown-Zeilen in Praeambel und ##-/###-Abschnitte.

    Ueberschriften innerhalb von Fenced Code Blocks (``` oder ~~~) werden ignoriert.
    """
    praeambel: list[tuple[int, str]] = []
    abschnitte: list[Abschnitt] = []
    aktuell_h2: Abschnitt | None = None
    aktuell_h3: Unterabschnitt | None = None

    fence_char: str | None = None
    fence_len = 0

    for zeile_nr, zeile in koerper_zeilen:
        in_fence_vorher = fence_char is not None
        fence_char, fence_len = _pruefe_fence_wechsel(zeile, fence_char, fence_len)
        in_fence = in_fence_vorher or (fence_char is not None)

        if not in_fence and zeile.startswith("### ") and not zeile.startswith("#### "):
            if aktuell_h2 is None:
                # ### vor erstem ## bleibt in der Praeambel (Aufrufer kann pruefen)
                praeambel.append((zeile_nr, zeile))
            else:
                aktuell_h3 = Unterabschnitt(
                    ueberschrift=zeile[4:].strip(),
                    zeile=zeile_nr,
                )
                aktuell_h2.unterabschnitte.append(aktuell_h3)
            continue

        if not in_fence and zeile.startswith("## ") and not zeile.startswith("### "):
            aktuell_h2 = Abschnitt(
                ueberschrift=zeile[3:].strip(),
                zeile=zeile_nr,
            )
            aktuell_h3 = None
            abschnitte.append(aktuell_h2)
            continue

        if aktuell_h3 is not None:
            aktuell_h3.zeilen.append((zeile_nr, zeile))
        elif aktuell_h2 is not None:
            aktuell_h2.kopf_zeilen.append((zeile_nr, zeile))
        else:
            praeambel.append((zeile_nr, zeile))

    return praeambel, abschnitte


def bereinige_inline_deko(text: str) -> str:
    """Entfernt umschliessende Fettdruck-/Backtick-Markierungen (Abschnitt 10.3)."""
    ergebnis = text.strip()
    while True:
        vorher = ergebnis
        if len(ergebnis) >= 4 and ergebnis.startswith("**") and ergebnis.endswith("**"):
            ergebnis = ergebnis[2:-2].strip()
        elif len(ergebnis) >= 4 and ergebnis.startswith("__") and ergebnis.endswith("__"):
            ergebnis = ergebnis[2:-2].strip()
        elif len(ergebnis) >= 2 and ergebnis.startswith("`") and ergebnis.endswith("`"):
            ergebnis = ergebnis[1:-1].strip()
        if ergebnis == vorher:
            break
    return ergebnis


def parse_eigenschaft(zeile: str, tolerant: bool = False) -> tuple[str, str] | None:
    """Parst eine '- schluessel: wert'-Zeile."""
    if not tolerant:
        match = EIGENSCHAFT_STRENG_MUSTER.match(zeile)
        if not match:
            return None
        return match.group(1).strip(), match.group(2).strip()

    match = EIGENSCHAFT_TOLERANT_MUSTER.match(zeile)
    if not match:
        return None
    schluessel = bereinige_inline_deko(match.group(1)).lower()
    if not re.match(r"^[a-z0-9_-]+$", schluessel):
        return None
    return schluessel, match.group(2).strip()


def parse_zahl(text: str) -> float | None:
    """Parst eine Zahl (Komma oder Punkt). Gibt None bei Fehler zurueck."""
    bereinigt = text.strip().replace(",", ".")
    try:
        wert = float(bereinigt)
    except ValueError:
        return None
    if wert != wert:  # NaN
        return None
    return wert


def parse_punkte_wert(text: str) -> float | None:
    """Parst Punkteangaben wie '2', '2,5', '2.5', '2/4' oder '2,5 / 4'."""
    bereinigt = bereinige_inline_deko(text)
    if "/" in bereinigt:
        teile = bereinigt.split("/", 1)
        zaehler = parse_zahl(teile[0])
        nenner = parse_zahl(teile[1])
        if zaehler is None or nenner is None:
            return None
        return zaehler
    return parse_zahl(bereinigt)


def formatiere_zahl(wert: float) -> str:
    """Formatiert ganze Zahlen ohne '.0', sonst kompakt."""
    if float(wert).is_integer():
        return str(int(wert))
    return f"{wert:g}"


def parse_tags_liste(wert: Any) -> list[str]:
    """Normalisiert Tags aus YAML-Liste oder kommagetrenntem String."""
    if wert is None:
        return []
    if isinstance(wert, str):
        rohe = wert.split(",")
    elif isinstance(wert, list):
        rohe = [str(item) for item in wert]
    else:
        raise ValueError("Tags muessen eine Liste oder ein Text sein.")
    ergebnis: list[str] = []
    for tag in rohe:
        sauber = bereinige_inline_deko(tag)
        if sauber and sauber not in ergebnis:
            ergebnis.append(sauber)
    return ergebnis


def fuehre_tags_zusammen(basis: list[str], extra: list[str]) -> list[str]:
    """Fuehrt zwei Tag-Listen ohne Duplikate in urspruenglicher Reihenfolge zusammen."""
    ergebnis = list(basis)
    for tag in extra:
        if tag and tag not in ergebnis:
            ergebnis.append(tag)
    return ergebnis


def wert_als_iso_string(wert: Any) -> str:
    """Wandelt YAML-Datum/Zeitstempel oder String konsistent in einen ISO-String um."""
    if isinstance(wert, (dt.datetime, dt.date)):
        return wert.isoformat()
    return str(wert).strip()


def pruefe_format_version(
    fm: dict[str, Any], pfad: Path | None = None
) -> tuple[int | None, list[FormatFehler]]:
    """Prueft das optionale Frontmatter-Feld 'format' (erwartet 1)."""
    if "format" not in fm:
        return None, []
    wert = fm["format"]
    if isinstance(wert, bool) or not isinstance(wert, int) or wert != 1:
        return None, [
            FormatFehler(
                f"Nicht unterstuetzte Formatversion 'format: {wert}' (erwartet: 1).",
                pfad,
                2,
            )
        ]
    return wert, []


def formatiere_yaml_wert(wert: Any) -> str:
    """Formatiert einen einfachen YAML-Skalar sauber und deterministisch."""
    if isinstance(wert, bool):
        return "true" if wert else "false"
    if isinstance(wert, int):
        return str(wert)
    if isinstance(wert, float):
        return formatiere_zahl(wert)
    text = str(wert)
    if text == "":
        return '""'
    # Quoting nur wenn fuer YAML noetig
    braucht_quotes = (
        text.startswith((" ", "\t", "-", "?", ":", "[", "]", "{", "}", "#", "&", "*", "!", "|", ">", "'", '"', "%", "@", "`"))
        or text.endswith((" ", "\t"))
        or ": " in text
        or " #" in text
        or "\n" in text
        or text.lower() in {"true", "false", "null", "yes", "no", "on", "off", "~"}
    )
    if braucht_quotes:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text
