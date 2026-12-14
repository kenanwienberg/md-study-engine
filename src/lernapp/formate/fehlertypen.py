"""Parser und Startkatalog fuer fehlertypen.md (Abschnitt 11)."""

from __future__ import annotations

import re
from pathlib import Path

from lernapp.formate.gemeinsam import (
    ID_MUSTER,
    FormatException,
    FormatFehler,
    parse_frontmatter,
    pruefe_format_version,
    zerlege_abschnitte,
)
from lernapp.formate.modelle import Fehlertyp, FehlertypenKatalog

EINTRAG_MUSTER = re.compile(r"^- ([a-z0-9-]+):\s*(.+)$")

STARTKATALOG_MD = """---
lernapp: fehlertypen
format: 1
---

# Fehlertypen

## Fundstelle
- fundstelle-fehlt: Norm nicht oder nur als „DSGVO“ genannt
- fundstelle-ungenau: Artikel richtig, aber Abs./S./lit. fehlt oder falsch
- falsche-norm: inhaltlich falsche Vorschrift gewählt

## Aufbau
- pruefungsschritt-fehlt: ein Schritt des Prüfschemas fehlt
- reihenfolge-falsch: Prüfungsschritte in falscher Reihenfolge
- ergebnis-fehlt: kein klares Ergebnis formuliert

## Inhalt
- subsumtion-fehlt: Norm genannt, aber nicht auf den Fall angewendet
- abwaegung-oberflaechlich: Interessenabwägung ohne konkrete Argumente
- begruendung-fehlt: Behauptung ohne „weil“-Begründung oder Herleitung
- begriff-falsch: Fachbegriff falsch verwendet oder verwechselt
- sachverhalt-uebersehen: wichtige Angabe aus dem Fall nicht genutzt

## Rechnen & Methode
- formel-falsch: falsche Formel oder falscher Ansatz gewählt
- rechenfehler: richtiger Ansatz, aber Rechen- oder Einheitenfehler

## Form
- unvollstaendig: Teilfrage nicht beantwortet
"""


def parse_fehlertypen(text: str, pfad: Path | None = None) -> FehlertypenKatalog:
    """Liest den Fehlertypen-Katalog (fehlertypen.md) nach Abschnitt 11 ein."""
    fm, koerper = parse_frontmatter(text, pfad=pfad)
    fehler: list[FormatFehler] = []

    if fm.get("lernapp") != "fehlertypen":
        fehler.append(
            FormatFehler(
                f"Frontmatter muss 'lernapp: fehlertypen' enthalten (gefunden: {fm.get('lernapp')!r}).",
                pfad,
                2,
            )
        )

    fmt_version, fmt_fehler = pruefe_format_version(fm, pfad=pfad)
    fehler.extend(fmt_fehler)

    _, abschnitte = zerlege_abschnitte(koerper)
    if not abschnitte:
        fehler.append(
            FormatFehler("Fehlertypen-Katalog enthaelt keine Kategorien ('## <Kategorie>').", pfad, 1)
        )

    eintraege: dict[str, Fehlertyp] = {}

    for abschnitt in abschnitte:
        kategorie = abschnitt.ueberschrift.strip()
        if not kategorie:
            fehler.append(FormatFehler("Leere Kategorien-Ueberschrift.", pfad, abschnitt.zeile))
            continue

        for z_nr, zeile in abschnitt.kopf_zeilen:
            if zeile.strip() == "":
                continue
            match = EINTRAG_MUSTER.match(zeile)
            if not match:
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Fehlertyp-Eintrag '{zeile.strip()}' (erwartet '- kuerzel: Beschreibung').",
                        pfad,
                        z_nr,
                    )
                )
                continue
            kuerzel = match.group(1).strip()
            beschreibung = match.group(2).strip()
            if not ID_MUSTER.match(kuerzel):
                fehler.append(
                    FormatFehler(
                        f"Ungueltiges Fehlertyp-Kuerzel '{kuerzel}' (erlaubt: a-z, 0-9, '-').",
                        pfad,
                        z_nr,
                    )
                )
                continue
            if not beschreibung:
                fehler.append(
                    FormatFehler(
                        f"Beschreibung fuer Fehlertyp '{kuerzel}' darf nicht leer sein.",
                        pfad,
                        z_nr,
                    )
                )
                continue
            if kuerzel in eintraege:
                fehler.append(
                    FormatFehler(
                        f"Doppeltes Fehlertyp-Kuerzel '{kuerzel}' (bereits in Zeile {eintraege[kuerzel].zeile}).",
                        pfad,
                        z_nr,
                    )
                )
                continue
            eintraege[kuerzel] = Fehlertyp(
                kuerzel=kuerzel,
                kategorie=kategorie,
                beschreibung=beschreibung,
                zeile=z_nr,
            )

    if not eintraege and not fehler:
        fehler.append(FormatFehler("Fehlertypen-Katalog enthaelt keine Eintraege.", pfad, 1))

    if fehler:
        raise FormatException(fehler)

    return FehlertypenKatalog(
        eintraege=eintraege,
        format_version=fmt_version,
        pfad=pfad,
    )


def schreibe_startkatalog(pfad: Path) -> bool:
    """Legt den Startkatalog an, falls die Datei noch nicht existiert (FA-04)."""
    if pfad.exists():
        return False
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(STARTKATALOG_MD, encoding="utf-8", newline="\n")
    return True
