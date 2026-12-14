"""Parser und Validierung fuer Quiz-Dateien (Abschnitt 8)."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from lernapp.formate.gemeinsam import (
    ID_MUSTER,
    FormatException,
    FormatFehler,
    fuehre_tags_zusammen,
    parse_eigenschaft,
    parse_frontmatter,
    parse_tags_liste,
    parse_zahl,
    pruefe_format_version,
    zerlege_abschnitte,
)
from lernapp.formate.modelle import Frage, FrageTyp, Option, Quiz

ERLAUBTE_FM_FELDER = {
    "lernapp",
    "format",
    "quiz_id",
    "titel",
    "tags",
    "zeit_min",
    "quelle",
}
ERLAUBTE_FRAGE_EIGENSCHAFTEN = {"typ", "punkte", "tags", "fundstelle", "mischen"}
ERLAUBTE_UNTERABSCHNITTE_ALLE = {"Frage", "Optionen", "Lösung", "Bewertung", "Erklärung"}

PFLICHT_ABSCHNITTE: dict[FrageTyp, set[str]] = {
    "mc": {"Frage", "Optionen"},
    "frei": {"Frage", "Lösung"},
    "karte": {"Frage", "Lösung"},
}

ERLAUBTE_ABSCHNITTE: dict[FrageTyp, set[str]] = {
    "mc": {"Frage", "Optionen", "Erklärung"},
    "frei": {"Frage", "Lösung", "Bewertung", "Erklärung"},
    "karte": {"Frage", "Lösung", "Erklärung"},
}

FRAGE_KOPF_TRENNER = re.compile(r"\s+[–—-]\s+")
OPTION_MUSTER = re.compile(r"^- \[([ xX])\] (.*)$")


def parse_quiz(text: str, pfad: Path | None = None) -> Quiz:
    """Parst und validiert eine Quiz-Markdown-Datei streng nach Abschnitt 8.1."""
    fm, koerper = parse_frontmatter(text, pfad=pfad)
    fehler: list[FormatFehler] = []

    # Unbekannte Frontmatter-Felder ablehnen
    for key in fm:
        if key not in ERLAUBTE_FM_FELDER:
            fehler.append(
                FormatFehler(f"Unbekanntes Frontmatter-Feld '{key}'.", pfad, 2)
            )

    if fm.get("lernapp") != "quiz":
        fehler.append(
            FormatFehler(
                f"Frontmatter muss 'lernapp: quiz' enthalten (gefunden: {fm.get('lernapp')!r}).",
                pfad,
                2,
            )
        )

    fmt_version, fmt_fehler = pruefe_format_version(fm, pfad=pfad)
    fehler.extend(fmt_fehler)

    quiz_id_raw = fm.get("quiz_id")
    quiz_id = ""
    if not isinstance(quiz_id_raw, str) or not quiz_id_raw.strip():
        fehler.append(FormatFehler("Pflichtfeld 'quiz_id' im Frontmatter fehlt.", pfad, 2))
    else:
        quiz_id = quiz_id_raw.strip()
        if not ID_MUSTER.match(quiz_id):
            fehler.append(
                FormatFehler(
                    f"Ungueltige quiz_id '{quiz_id}' (erlaubt: Kleinbuchstaben a-z, Ziffern 0-9 und '-').",
                    pfad,
                    2,
                )
            )

    titel_raw = fm.get("titel")
    titel = ""
    if not isinstance(titel_raw, str) or not titel_raw.strip():
        fehler.append(FormatFehler("Pflichtfeld 'titel' im Frontmatter fehlt.", pfad, 2))
    else:
        titel = titel_raw.strip()

    quiz_tags: list[str] = []
    if "tags" in fm and fm["tags"] is not None:
        if not isinstance(fm["tags"], list):
            fehler.append(
                FormatFehler("Frontmatter-Feld 'tags' muss eine Liste sein (z. B. [a, b]).", pfad, 2)
            )
        else:
            quiz_tags = parse_tags_liste(fm["tags"])

    zeit_min: int | None = None
    if "zeit_min" in fm and fm["zeit_min"] is not None:
        zm = fm["zeit_min"]
        if isinstance(zm, bool) or not isinstance(zm, int) or zm <= 0:
            fehler.append(
                FormatFehler(
                    f"Frontmatter-Feld 'zeit_min' muss eine positive ganze Zahl sein (gefunden: {zm!r}).",
                    pfad,
                    2,
                )
            )
        else:
            zeit_min = zm

    quelle: str | None = None
    if "quelle" in fm and fm["quelle"] is not None:
        quelle = str(fm["quelle"]).strip() or None

    praeambel, abschnitte = zerlege_abschnitte(koerper)

    # Pruefe auf verwaiste ###-Abschnitte vor der ersten Frage
    for zeile_nr, zeile in praeambel:
        if zeile.startswith("### ") and not zeile.startswith("#### "):
            fehler.append(
                FormatFehler(
                    f"Unerwarteter Abschnitt '{zeile.strip()}' vor der ersten Frage.",
                    pfad,
                    zeile_nr,
                )
            )

    if not abschnitte:
        fehler.append(FormatFehler("Quiz enthaelt keine Fragen ('## <Frage-ID>').", pfad, 1))

    fragen: list[Frage] = []
    gesehene_frage_ids: dict[str, int] = {}

    for abschnitt in abschnitte:
        teile = FRAGE_KOPF_TRENNER.split(abschnitt.ueberschrift, maxsplit=1)
        frage_id = teile[0].strip()
        frage_titel = teile[1].strip() if len(teile) > 1 and teile[1].strip() else None

        if not ID_MUSTER.match(frage_id):
            fehler.append(
                FormatFehler(
                    f"Ungueltige Frage-ID '{frage_id}' (erlaubt: a-z, 0-9, '-').",
                    pfad,
                    abschnitt.zeile,
                    frage_id,
                )
            )
        elif frage_id in gesehene_frage_ids:
            fehler.append(
                FormatFehler(
                    f"Doppelte Frage-ID '{frage_id}' (bereits in Zeile {gesehene_frage_ids[frage_id]}).",
                    pfad,
                    abschnitt.zeile,
                    frage_id,
                )
            )
        else:
            gesehene_frage_ids[frage_id] = abschnitt.zeile

        # Eigenschaften unterhalb von ## <Frage-ID>
        eigenschaften: dict[str, tuple[int, str]] = {}
        for zeile_nr, zeile in abschnitt.kopf_zeilen:
            if zeile.strip() == "":
                continue
            parsed = parse_eigenschaft(zeile, tolerant=False)
            if parsed is None:
                fehler.append(
                    FormatFehler(
                        f"Ungueltige Eigenschaftszeile '{zeile.strip()}' (erwartet: '- schluessel: wert').",
                        pfad,
                        zeile_nr,
                        frage_id,
                    )
                )
                continue
            schluessel, wert = parsed
            if schluessel not in ERLAUBTE_FRAGE_EIGENSCHAFTEN:
                fehler.append(
                    FormatFehler(
                        f"Unbekannte Eigenschaft '{schluessel}'.",
                        pfad,
                        zeile_nr,
                        frage_id,
                    )
                )
                continue
            if schluessel in eigenschaften:
                fehler.append(
                    FormatFehler(
                        f"Doppelte Eigenschaft '{schluessel}'.",
                        pfad,
                        zeile_nr,
                        frage_id,
                    )
                )
                continue
            eigenschaften[schluessel] = (zeile_nr, wert)

        # typ pruefen
        typ: FrageTyp | None = None
        if "typ" not in eigenschaften:
            fehler.append(
                FormatFehler("Pflichteigenschaft 'typ' fehlt.", pfad, abschnitt.zeile, frage_id)
            )
        else:
            typ_zeile, typ_wert = eigenschaften["typ"]
            if typ_wert not in ("mc", "frei", "karte"):
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Fragetyp '{typ_wert}' (erlaubt: mc, frei, karte).",
                        pfad,
                        typ_zeile,
                        frage_id,
                    )
                )
            else:
                typ = typ_wert  # type: ignore[assignment]

        # punkte pruefen
        punkte = 1.0
        if "punkte" in eigenschaften:
            p_zeile, p_wert = eigenschaften["punkte"]
            parsed_p = parse_zahl(p_wert)
            if parsed_p is None or parsed_p <= 0:
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Punktewert '{p_wert}' (erwartet positive Zahl).",
                        pfad,
                        p_zeile,
                        frage_id,
                    )
                )
            else:
                punkte = parsed_p
        elif typ == "frei":
            fehler.append(
                FormatFehler(
                    "Pflichteigenschaft 'punkte' fehlt bei Freitext-Frage (typ: frei).",
                    pfad,
                    abschnitt.zeile,
                    frage_id,
                )
            )

        # mischen pruefen
        mischen = True
        if "mischen" in eigenschaften:
            m_zeile, m_wert = eigenschaften["mischen"]
            if typ is not None and typ != "mc":
                fehler.append(
                    FormatFehler(
                        "Eigenschaft 'mischen' ist nur bei 'typ: mc' erlaubt.",
                        pfad,
                        m_zeile,
                        frage_id,
                    )
                )
            elif m_wert.lower() in ("nein", "false"):
                mischen = False
            elif m_wert.lower() in ("ja", "true"):
                mischen = True
            else:
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Wert fuer 'mischen': '{m_wert}' (erwartet: ja oder nein).",
                        pfad,
                        m_zeile,
                        frage_id,
                    )
                )

        # tags & fundstelle
        frage_eigene_tags = (
            parse_tags_liste(eigenschaften["tags"][1]) if "tags" in eigenschaften else []
        )
        zusammengefuehrte_tags = fuehre_tags_zusammen(quiz_tags, frage_eigene_tags)
        fundstelle = (
            eigenschaften["fundstelle"][1].strip() or None
            if "fundstelle" in eigenschaften
            else None
        )

        # Unterabschnitte (### ...)
        unterabschnitte_map: dict[str, tuple[int, str, list[tuple[int, str]]]] = {}
        for ua in abschnitt.unterabschnitte:
            name = ua.ueberschrift
            if name not in ERLAUBTE_UNTERABSCHNITTE_ALLE:
                fehler.append(
                    FormatFehler(
                        f"Unbekannter Abschnitt '### {name}'.",
                        pfad,
                        ua.zeile,
                        frage_id,
                    )
                )
                continue
            if name in unterabschnitte_map:
                fehler.append(
                    FormatFehler(
                        f"Doppelter Abschnitt '### {name}'.",
                        pfad,
                        ua.zeile,
                        frage_id,
                    )
                )
                continue
            unterabschnitte_map[name] = (ua.zeile, ua.inhalt(), ua.zeilen)

        if typ is not None:
            for pflicht in sorted(PFLICHT_ABSCHNITTE[typ]):
                if pflicht not in unterabschnitte_map:
                    fehler.append(
                        FormatFehler(
                            f"Pflichtabschnitt '### {pflicht}' fehlt fuer Typ '{typ}'.",
                            pfad,
                            abschnitt.zeile,
                            frage_id,
                        )
                    )
            for name, (ua_zeile, _, _) in unterabschnitte_map.items():
                if name not in ERLAUBTE_ABSCHNITTE[typ]:
                    fehler.append(
                        FormatFehler(
                            f"Abschnitt '### {name}' ist fuer Typ '{typ}' nicht erlaubt.",
                            pfad,
                            ua_zeile,
                            frage_id,
                        )
                    )

        frage_md = unterabschnitte_map["Frage"][1] if "Frage" in unterabschnitte_map else ""
        if "Frage" in unterabschnitte_map and not frage_md.strip():
            fehler.append(
                FormatFehler(
                    "Abschnitt '### Frage' darf nicht leer sein.",
                    pfad,
                    unterabschnitte_map["Frage"][0],
                    frage_id,
                )
            )

        loesung_md = unterabschnitte_map["Lösung"][1] if "Lösung" in unterabschnitte_map else None
        if loesung_md is not None and not loesung_md.strip():
            fehler.append(
                FormatFehler(
                    "Abschnitt '### Lösung' darf nicht leer sein.",
                    pfad,
                    unterabschnitte_map["Lösung"][0],
                    frage_id,
                )
            )

        bewertung_md = (
            unterabschnitte_map["Bewertung"][1] if "Bewertung" in unterabschnitte_map else None
        )
        erklaerung_md = (
            unterabschnitte_map["Erklärung"][1] if "Erklärung" in unterabschnitte_map else None
        )

        # Optionen fuer MC parsen
        optionen: list[Option] = []
        if typ == "mc" and "Optionen" in unterabschnitte_map:
            opt_zeile, _, opt_zeilen = unterabschnitte_map["Optionen"]
            for z_nr, z_text in opt_zeilen:
                if z_text.strip() == "":
                    continue
                match = OPTION_MUSTER.match(z_text)
                if not match:
                    fehler.append(
                        FormatFehler(
                            f"Ungueltige Option '{z_text.strip()}' (erwartet '- [ ] Text' oder '- [x] Text').",
                            pfad,
                            z_nr,
                            frage_id,
                        )
                    )
                    continue
                opt_text = match.group(2).strip()
                if not opt_text:
                    fehler.append(
                        FormatFehler(
                            "Optionstext darf nicht leer sein.",
                            pfad,
                            z_nr,
                            frage_id,
                        )
                    )
                    continue
                optionen.append(Option(text=opt_text, richtig=match.group(1).lower() == "x"))

            if len(optionen) < 2 or len(optionen) > 9:
                fehler.append(
                    FormatFehler(
                        f"MC-Frage benoetigt 2 bis 9 Optionen (gefunden: {len(optionen)}).",
                        pfad,
                        opt_zeile,
                        frage_id,
                    )
                )
            if not any(opt.richtig for opt in optionen):
                fehler.append(
                    FormatFehler(
                        "MC-Frage muss mindestens eine richtige Option ('- [x]') haben.",
                        pfad,
                        opt_zeile,
                        frage_id,
                    )
                )

        if typ is not None:
            fragen.append(
                Frage(
                    frage_id=frage_id,
                    quiz_id=quiz_id,
                    typ=typ,
                    titel=frage_titel,
                    tags=zusammengefuehrte_tags,
                    punkte=punkte,
                    fundstelle=fundstelle,
                    frage_md=frage_md,
                    optionen=optionen,
                    loesung_md=loesung_md,
                    bewertung_md=bewertung_md,
                    erklaerung_md=erklaerung_md,
                    mischen=mischen,
                    zeile=abschnitt.zeile,
                )
            )

    if fehler:
        raise FormatException(fehler)

    return Quiz(
        quiz_id=quiz_id,
        titel=titel,
        fragen=fragen,
        tags=quiz_tags,
        zeit_min=zeit_min,
        quelle=quelle,
        format_version=fmt_version if fmt_version is not None else 1,
        pfad=pfad,
    )


def pruefe_quizze_eindeutigkeit(quizze: list[Quiz]) -> dict[Path | str, list[FormatFehler]]:
    """Prueft doppelte quiz_id und frage_id ueber mehrere Quiz-Dateien (FA-12, AK-12).

    Liefert eine Zuordnung (Dateipfad oder quiz_id -> Liste von FormatFehlern),
    wobei bei Konflikten immer alle beteiligten Dateien gemeldet werden.
    """
    ergebnis: dict[Path | str, list[FormatFehler]] = defaultdict(list)

    nach_quiz_id: dict[str, list[Quiz]] = defaultdict(list)
    nach_frage_id: dict[str, list[tuple[Quiz, Frage]]] = defaultdict(list)

    for quiz in quizze:
        nach_quiz_id[quiz.quiz_id].append(quiz)
        for frage in quiz.fragen:
            nach_frage_id[frage.frage_id].append((quiz, frage))

    for qid, gruppe in nach_quiz_id.items():
        if len(gruppe) > 1:
            orte = ", ".join(str(q.pfad or q.quiz_id) for q in gruppe)
            for quiz in gruppe:
                schluessel: Path | str = quiz.pfad if quiz.pfad is not None else quiz.quiz_id
                ergebnis[schluessel].append(
                    FormatFehler(
                        f"Doppelte quiz_id '{qid}' in mehreren Dateien ({orte}).",
                        pfad=quiz.pfad,
                        zeile=2,
                    )
                )

    for fid, gruppe in nach_frage_id.items():
        # Nur dateiuebergreifende Duplikate (innerhalb einer Datei prueft parse_quiz bereits)
        beteiligte_quizze = {id(q) for q, _ in gruppe}
        if len(beteiligte_quizze) > 1:
            orte = ", ".join(str(q.pfad or q.quiz_id) for q, _ in gruppe)
            for quiz, frage in gruppe:
                schluessel = quiz.pfad if quiz.pfad is not None else quiz.quiz_id
                ergebnis[schluessel].append(
                    FormatFehler(
                        f"Doppelte Frage-ID '{fid}' in mehreren Dateien ({orte}).",
                        pfad=quiz.pfad,
                        zeile=frage.zeile,
                        frage_id=fid,
                    )
                )

    return dict(ergebnis)
