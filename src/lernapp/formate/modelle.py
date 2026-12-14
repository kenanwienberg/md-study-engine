"""Datenmodelle fuer Quizze, Sitzungen, Bewertungen und Fehlertypen."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

FrageTyp = Literal["mc", "frei", "karte"]
SitzungModus = Literal["klausur", "uebung"]
SitzungStatus = Literal["in_bearbeitung", "abgegeben"]
McErgebnis = Literal["richtig", "falsch"]


@dataclass(frozen=True)
class Option:
    """Eine Antwortoption einer Multiple-Choice-Frage."""

    text: str
    richtig: bool


@dataclass
class Frage:
    """Eine einzelne Frage innerhalb eines Quiz."""

    frage_id: str
    quiz_id: str
    typ: FrageTyp
    frage_md: str
    titel: str | None = None
    tags: list[str] = field(default_factory=list)
    punkte: float = 1.0
    fundstelle: str | None = None
    optionen: list[Option] = field(default_factory=list)
    loesung_md: str | None = None
    bewertung_md: str | None = None
    erklaerung_md: str | None = None
    mischen: bool = True
    zeile: int | None = None


@dataclass
class Quiz:
    """Ein geparstes Quiz aus quizze/*.md."""

    quiz_id: str
    titel: str
    fragen: list[Frage]
    tags: list[str] = field(default_factory=list)
    zeit_min: int | None = None
    quelle: str | None = None
    format_version: int = 1
    pfad: Path | None = None


@dataclass
class Antwort:
    """Eine Antwort zu einer Frage innerhalb einer Sitzung."""

    antwort_id: str
    frage_id: str
    typ: FrageTyp
    frage_kopie_md: str
    tags: list[str] = field(default_factory=list)
    max_punkte: float = 1.0
    fundstelle: str | None = None
    dauer_s: int | None = None
    antwort_text: str | None = None
    gewaehlt: list[str] = field(default_factory=list)
    richtig: list[str] = field(default_factory=list)
    ergebnis: McErgebnis | None = None
    selbst: int | None = None
    geraten: bool = False
    musterloesung_md: str | None = None
    bewertungskriterien_md: str | None = None


@dataclass(frozen=True)
class GemeldeteFrage:
    """Eine vom Lernenden als fehlerhaft/unklar gemeldete Frage (FA-34)."""

    frage_id: str
    kommentar: str
    grund: str | None = None


@dataclass
class Sitzung:
    """Eine Bearbeitung eines Quiz (sitzungen/<sitzung_id>.md)."""

    sitzung_id: str
    quiz_id: str
    quiz_titel: str
    modus: SitzungModus
    status: SitzungStatus
    start: str
    antworten: list[Antwort] = field(default_factory=list)
    abgabe: str | None = None
    zeit_min: int | None = None
    zeit_ueberschritten_s: int | None = None
    dauer_s: int | None = None
    app_version: str = "0.1.0"
    format_version: int | None = 1
    gemeldet: list[GemeldeteFrage] = field(default_factory=list)
    pfad: Path | None = None


@dataclass(frozen=True)
class Meldung:
    """Hinweis oder Fehler beim fehlertoleranten Einlesen von Bewertungen."""

    art: str
    nachricht: str
    zeile: int | None = None
    antwort_id: str | None = None
    pfad: Path | None = None

    def __str__(self) -> str:
        teile: list[str] = []
        if self.pfad is not None:
            loc = str(self.pfad)
            if self.zeile is not None:
                loc = f"{loc}:{self.zeile}"
            teile.append(loc)
        elif self.zeile is not None:
            teile.append(f"Zeile {self.zeile}")
        if self.antwort_id:
            teile.append(f"[{self.antwort_id}]")
        prefix = " ".join(teile)
        return f"{prefix}: {self.nachricht}" if prefix else self.nachricht


@dataclass
class BewertungsEintrag:
    """Bewertung einer einzelnen Antwort durch Claude."""

    antwort_id: str
    punkte: float | None = None
    fehlertypen: list[str] = field(default_factory=list)
    unbekannte_fehlertypen: list[str] = field(default_factory=list)
    feedback_md: str = ""
    zeile: int | None = None


@dataclass(frozen=True)
class Empfehlung:
    """Ein konkreter naechster Lernschritt aus ## Empfehlungen."""

    text: str
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FragenKorrektur:
    """Hinweis auf eine fehlerhafte Frage/Musterloesung aus ## Fragenkorrekturen."""

    frage_id: str
    hinweis: str


@dataclass(frozen=True)
class NeuerFehlertypVorschlag:
    """Vorschlag fuer einen neuen Fehlertyp aus ## Neue Fehlertypen."""

    kuerzel: str
    beschreibung: str


@dataclass
class Bewertung:
    """Eine geparste Bewertung aus bewertungen/<sitzung_id>.md."""

    sitzung_id: str
    datum: str
    bewertet_von: str | None = None
    format_version: int | None = 1
    gesamt_md: str | None = None
    gesamt_punkte_text: str | None = None
    eintraege: dict[str, BewertungsEintrag] = field(default_factory=dict)
    empfehlungen: list[Empfehlung] = field(default_factory=list)
    fragenkorrekturen: list[FragenKorrektur] = field(default_factory=list)
    neue_fehlertypen: list[NeuerFehlertypVorschlag] = field(default_factory=list)
    meldungen: list[Meldung] = field(default_factory=list)
    pfad: Path | None = None


@dataclass(frozen=True)
class Fehlertyp:
    """Ein Eintrag im Fehlertypen-Katalog."""

    kuerzel: str
    kategorie: str
    beschreibung: str
    zeile: int | None = None


@dataclass
class FehlertypenKatalog:
    """Der geparste Fehlertypen-Katalog (fehlertypen.md)."""

    eintraege: dict[str, Fehlertyp] = field(default_factory=dict)
    format_version: int | None = 1
    pfad: Path | None = None

    def __contains__(self, kuerzel: object) -> bool:
        return kuerzel in self.eintraege

    def __len__(self) -> int:
        return len(self.eintraege)

    def get(self, kuerzel: str) -> Fehlertyp | None:
        return self.eintraege.get(kuerzel)
