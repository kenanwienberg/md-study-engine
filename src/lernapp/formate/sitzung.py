"""Parser und Writer fuer Sitzungsdateien (Abschnitt 9, Round-Trip-sicher)."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from lernapp import __version__
from lernapp.formate.gemeinsam import (
    FormatException,
    FormatFehler,
    formatiere_yaml_wert,
    formatiere_zahl,
    parse_eigenschaft,
    parse_frontmatter,
    parse_tags_liste,
    parse_zahl,
    pruefe_format_version,
    wert_als_iso_string,
    zerlege_abschnitte,
)
from lernapp.formate.modelle import (
    Antwort,
    Frage,
    FrageTyp,
    GemeldeteFrage,
    McErgebnis,
    Quiz,
    Sitzung,
    SitzungModus,
    SitzungStatus,
)

KEINE_ANTWORT_MARKER = "_(keine Antwort)_"
GEMELDET_MIT_GRUND_MUSTER = re.compile(r"^- ([a-z0-9-]+)\s+\(([^)]+)\):\s*(.*)$")
GEMELDET_OHNE_GRUND_MUSTER = re.compile(r"^- ([a-z0-9-]+):\s*(.*)$")

MC_BUCHSTABEN = "ABCDEFGHI"


def kodiere_antwort_zitat(text: str | None) -> str:
    """Kodiert eine Freitext-Antwort als Markdown-Zitatblock (Abschnitt 9.1 Nr. 4)."""
    if text is None or text == "":
        return f"> {KEINE_ANTWORT_MARKER}"
    zeilen: list[str] = []
    for zeile in text.split("\n"):
        if zeile == "":
            zeilen.append(">")
        else:
            zeilen.append(f"> {zeile}")
    return "\n".join(zeilen)


def dekodiere_antwort_zitat(zeilen: list[tuple[int, str]]) -> str | None:
    """Dekodiert einen Markdown-Zitatblock verlustfrei in den urspruenglichen Text."""
    roh = [text for _, text in zeilen]
    while roh and roh[0].strip() == "":
        roh.pop(0)
    while roh and roh[-1].strip() == "":
        roh.pop()
    if not roh:
        return None
    if len(roh) == 1 and roh[0].strip() == f"> {KEINE_ANTWORT_MARKER}":
        return None

    ergebnis: list[str] = []
    for zeile in roh:
        if zeile == ">":
            ergebnis.append("")
        elif zeile.startswith("> "):
            ergebnis.append(zeile[2:])
        elif zeile.startswith(">"):
            ergebnis.append(zeile[1:])
        else:
            ergebnis.append(zeile)
    return "\n".join(ergebnis)


def _formatiere_start_ueberschrift(start_iso: str) -> str:
    """Formatiert einen ISO-Zeitstempel als 'TT.MM.JJJJ HH:MM' fuer die H1-Ueberschrift."""
    try:
        zeitpunkt = dt.datetime.fromisoformat(start_iso)
    except ValueError:
        return start_iso
    return zeitpunkt.strftime("%d.%m.%Y %H:%M")


def formatiere_mc_frage_kopie(frage: Frage) -> str:
    """Erzeugt den Abschnittstext fuer ### Frage einer MC-Frage in Originalreihenfolge."""
    opt_zeilen = [
        f"{MC_BUCHSTABEN[idx]}. {opt.text}" for idx, opt in enumerate(frage.optionen)
    ]
    if not opt_zeilen:
        return frage.frage_md
    return f"{frage.frage_md}\n\n" + "\n".join(opt_zeilen)


def erstelle_sitzung_aus_quiz(
    quiz: Quiz,
    sitzung_id: str,
    start: str,
    modus: SitzungModus = "klausur",
    app_version: str = __version__,
) -> Sitzung:
    """Legt eine neue Sitzung im Status 'in_bearbeitung' aus einem Quiz an."""
    antworten: list[Antwort] = []
    for idx, frage in enumerate(quiz.fragen, start=1):
        antwort_id = f"{sitzung_id}#{idx:03d}"
        if frage.typ == "mc":
            frage_kopie = formatiere_mc_frage_kopie(frage)
            richtig = [
                MC_BUCHSTABEN[opt_idx]
                for opt_idx, opt in enumerate(frage.optionen)
                if opt.richtig
            ]
            antworten.append(
                Antwort(
                    antwort_id=antwort_id,
                    frage_id=frage.frage_id,
                    typ="mc",
                    frage_kopie_md=frage_kopie,
                    tags=list(frage.tags),
                    max_punkte=frage.punkte,
                    fundstelle=frage.fundstelle,
                    richtig=richtig,
                )
            )
        else:
            antworten.append(
                Antwort(
                    antwort_id=antwort_id,
                    frage_id=frage.frage_id,
                    typ=frage.typ,
                    frage_kopie_md=frage.frage_md,
                    tags=list(frage.tags),
                    max_punkte=frage.punkte,
                    fundstelle=frage.fundstelle,
                    musterloesung_md=frage.loesung_md,
                    bewertungskriterien_md=frage.bewertung_md,
                )
            )

    return Sitzung(
        sitzung_id=sitzung_id,
        quiz_id=quiz.quiz_id,
        quiz_titel=quiz.titel,
        modus=modus,
        status="in_bearbeitung",
        start=start,
        zeit_min=quiz.zeit_min,
        app_version=app_version,
        format_version=1,
        antworten=antworten,
    )


def _parse_buchstaben_liste(wert: str) -> list[str]:
    return [teil.strip().upper() for teil in wert.split(",") if teil.strip()]


def parse_sitzung(text: str, pfad: Path | None = None) -> Sitzung:
    """Liest eine Sitzungsdatei nach Abschnitt 9 ein."""
    fm, koerper = parse_frontmatter(text, pfad=pfad)
    fehler: list[FormatFehler] = []

    if fm.get("lernapp") != "sitzung":
        fehler.append(
            FormatFehler(
                f"Frontmatter muss 'lernapp: sitzung' enthalten (gefunden: {fm.get('lernapp')!r}).",
                pfad,
                2,
            )
        )

    fmt_version, fmt_fehler = pruefe_format_version(fm, pfad=pfad)
    fehler.extend(fmt_fehler)

    def _pflicht_str(feld: str) -> str:
        wert = fm.get(feld)
        if wert is None or str(wert).strip() == "":
            fehler.append(FormatFehler(f"Pflichtfeld '{feld}' im Frontmatter fehlt.", pfad, 2))
            return ""
        return wert_als_iso_string(wert) if feld in ("start", "abgabe") else str(wert).strip()

    sitzung_id = _pflicht_str("sitzung_id")
    quiz_id = _pflicht_str("quiz_id")
    quiz_titel = _pflicht_str("quiz_titel")
    start = _pflicht_str("start")

    modus_raw = str(fm.get("modus", "")).strip()
    modus: SitzungModus = "klausur"
    if modus_raw not in ("klausur", "uebung"):
        fehler.append(
            FormatFehler(
                f"Ungueltiger Modus '{modus_raw}' (erlaubt: klausur, uebung).",
                pfad,
                2,
            )
        )
    else:
        modus = modus_raw  # type: ignore[assignment]

    status_raw = str(fm.get("status", "")).strip()
    status: SitzungStatus = "in_bearbeitung"
    if status_raw not in ("in_bearbeitung", "abgegeben"):
        fehler.append(
            FormatFehler(
                f"Ungueltiger Status '{status_raw}' (erlaubt: in_bearbeitung, abgegeben).",
                pfad,
                2,
            )
        )
    else:
        status = status_raw  # type: ignore[assignment]

    abgabe = wert_als_iso_string(fm["abgabe"]) if fm.get("abgabe") is not None else None

    def _opt_int(feld: str) -> int | None:
        if feld not in fm or fm[feld] is None:
            return None
        wert = fm[feld]
        if isinstance(wert, bool) or not isinstance(wert, int):
            fehler.append(
                FormatFehler(
                    f"Frontmatter-Feld '{feld}' muss eine ganze Zahl sein (gefunden: {wert!r}).",
                    pfad,
                    2,
                )
            )
            return None
        return wert

    zeit_min = _opt_int("zeit_min")
    zeit_ueberschritten_s = _opt_int("zeit_ueberschritten_s")
    dauer_s = _opt_int("dauer_s")
    app_version = str(fm.get("app_version", __version__)).strip()

    _, abschnitte = zerlege_abschnitte(koerper)
    antworten: list[Antwort] = []
    gemeldet: list[GemeldeteFrage] = []

    for abschnitt in abschnitte:
        titel_norm = abschnitt.ueberschrift.strip()
        if titel_norm == "Statistik":
            continue
        if titel_norm == "Gemeldete Fragen":
            for z_nr, zeile in abschnitt.kopf_zeilen:
                if zeile.strip() == "":
                    continue
                m_grund = GEMELDET_MIT_GRUND_MUSTER.match(zeile)
                if m_grund:
                    gemeldet.append(
                        GemeldeteFrage(
                            frage_id=m_grund.group(1).strip(),
                            grund=m_grund.group(2).strip(),
                            kommentar=m_grund.group(3).strip(),
                        )
                    )
                    continue
                m_ohne = GEMELDET_OHNE_GRUND_MUSTER.match(zeile)
                if m_ohne:
                    gemeldet.append(
                        GemeldeteFrage(
                            frage_id=m_ohne.group(1).strip(),
                            kommentar=m_ohne.group(2).strip(),
                        )
                    )
                    continue
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Eintrag in '## Gemeldete Fragen': '{zeile.strip()}'.",
                        pfad,
                        z_nr,
                    )
                )
            continue

        antwort_id = titel_norm
        eigenschaften: dict[str, tuple[int, str]] = {}
        for z_nr, zeile in abschnitt.kopf_zeilen:
            if zeile.strip() == "":
                continue
            parsed = parse_eigenschaft(zeile, tolerant=False)
            if parsed is None:
                fehler.append(
                    FormatFehler(
                        f"Ungueltige Eigenschaftszeile '{zeile.strip()}'.",
                        pfad,
                        z_nr,
                        antwort_id,
                    )
                )
                continue
            eigenschaften[parsed[0]] = (z_nr, parsed[1])

        frage_id = eigenschaften["frage_id"][1] if "frage_id" in eigenschaften else ""
        if not frage_id:
            fehler.append(
                FormatFehler("Eigenschaft 'frage_id' fehlt.", pfad, abschnitt.zeile, antwort_id)
            )

        typ_wert = eigenschaften["typ"][1] if "typ" in eigenschaften else ""
        typ: FrageTyp = "frei"
        if typ_wert not in ("mc", "frei", "karte"):
            fehler.append(
                FormatFehler(
                    f"Ungueltiger Fragetyp '{typ_wert}'.",
                    pfad,
                    abschnitt.zeile,
                    antwort_id,
                )
            )
        else:
            typ = typ_wert  # type: ignore[assignment]

        tags = parse_tags_liste(eigenschaften["tags"][1]) if "tags" in eigenschaften else []
        max_punkte = 1.0
        if "max_punkte" in eigenschaften:
            p_zeile, p_text = eigenschaften["max_punkte"]
            p_val = parse_zahl(p_text)
            if p_val is None or p_val <= 0:
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Wert fuer 'max_punkte': '{p_text}'.",
                        pfad,
                        p_zeile,
                        antwort_id,
                    )
                )
            else:
                max_punkte = p_val

        fundstelle = (
            eigenschaften["fundstelle"][1].strip() or None
            if "fundstelle" in eigenschaften
            else None
        )
        gewaehlt = (
            _parse_buchstaben_liste(eigenschaften["gewaehlt"][1])
            if "gewaehlt" in eigenschaften
            else []
        )
        richtig = (
            _parse_buchstaben_liste(eigenschaften["richtig"][1])
            if "richtig" in eigenschaften
            else []
        )

        ergebnis: McErgebnis | None = None
        if "ergebnis" in eigenschaften:
            erg_zeile, erg_wert = eigenschaften["ergebnis"]
            if erg_wert not in ("richtig", "falsch"):
                fehler.append(
                    FormatFehler(
                        f"Ungueltiges Ergebnis '{erg_wert}' (erwartet: richtig oder falsch).",
                        pfad,
                        erg_zeile,
                        antwort_id,
                    )
                )
            else:
                ergebnis = erg_wert  # type: ignore[assignment]

        geraten = False
        if "geraten" in eigenschaften:
            geraten = eigenschaften["geraten"][1].strip().lower() in ("ja", "true", "1")

        selbst: int | None = None
        if "selbst" in eigenschaften:
            s_zeile, s_wert = eigenschaften["selbst"]
            try:
                selbst_int = int(s_wert)
                if selbst_int not in (1, 2, 3, 4):
                    raise ValueError
                selbst = selbst_int
            except ValueError:
                fehler.append(
                    FormatFehler(
                        f"Ungueltige Selbsteinschaetzung 'selbst: {s_wert}' (erwartet 1-4).",
                        pfad,
                        s_zeile,
                        antwort_id,
                    )
                )

        antwort_dauer_s: int | None = None
        if "dauer_s" in eigenschaften:
            d_zeile, d_wert = eigenschaften["dauer_s"]
            try:
                antwort_dauer_s = int(d_wert)
            except ValueError:
                fehler.append(
                    FormatFehler(
                        f"Ungueltiger Wert fuer 'dauer_s': '{d_wert}'.",
                        pfad,
                        d_zeile,
                        antwort_id,
                    )
                )

        ua_map = {ua.ueberschrift: ua for ua in abschnitt.unterabschnitte}
        frage_kopie_md = ua_map["Frage"].inhalt() if "Frage" in ua_map else ""
        antwort_text = (
            dekodiere_antwort_zitat(ua_map["Antwort"].zeilen) if "Antwort" in ua_map else None
        )
        musterloesung_md = (
            ua_map["Musterlösung"].inhalt() if "Musterlösung" in ua_map else None
        )
        bewertungskriterien_md = (
            ua_map["Bewertungskriterien"].inhalt()
            if "Bewertungskriterien" in ua_map
            else None
        )

        antworten.append(
            Antwort(
                antwort_id=antwort_id,
                frage_id=frage_id,
                typ=typ,
                frage_kopie_md=frage_kopie_md,
                tags=tags,
                max_punkte=max_punkte,
                fundstelle=fundstelle,
                dauer_s=antwort_dauer_s,
                antwort_text=antwort_text,
                gewaehlt=gewaehlt,
                richtig=richtig,
                ergebnis=ergebnis,
                selbst=selbst,
                geraten=geraten,
                musterloesung_md=musterloesung_md,
                bewertungskriterien_md=bewertungskriterien_md,
            )
        )

    if fehler:
        raise FormatException(fehler)

    return Sitzung(
        sitzung_id=sitzung_id,
        quiz_id=quiz_id,
        quiz_titel=quiz_titel,
        modus=modus,
        status=status,
        start=start,
        abgabe=abgabe,
        zeit_min=zeit_min,
        zeit_ueberschritten_s=zeit_ueberschritten_s,
        dauer_s=dauer_s,
        app_version=app_version,
        format_version=fmt_version,
        antworten=antworten,
        gemeldet=gemeldet,
        pfad=pfad,
    )


def schreibe_sitzung(sitzung: Sitzung) -> str:
    """Serialisiert eine Sitzung deterministisch als UTF-8/LF-Markdown (Abschnitt 9)."""
    zeilen: list[str] = ["---", "lernapp: sitzung"]

    if sitzung.format_version is not None:
        zeilen.append(f"format: {sitzung.format_version}")
    zeilen.append(f"sitzung_id: {formatiere_yaml_wert(sitzung.sitzung_id)}")
    zeilen.append(f"quiz_id: {formatiere_yaml_wert(sitzung.quiz_id)}")
    zeilen.append(f"quiz_titel: {formatiere_yaml_wert(sitzung.quiz_titel)}")
    zeilen.append(f"modus: {sitzung.modus}")
    zeilen.append(f"status: {sitzung.status}")
    zeilen.append(f"start: {sitzung.start}")
    if sitzung.abgabe is not None:
        zeilen.append(f"abgabe: {sitzung.abgabe}")
    if sitzung.zeit_min is not None:
        zeilen.append(f"zeit_min: {sitzung.zeit_min}")
    if sitzung.zeit_ueberschritten_s is not None:
        zeilen.append(f"zeit_ueberschritten_s: {sitzung.zeit_ueberschritten_s}")
    if sitzung.dauer_s is not None:
        zeilen.append(f"dauer_s: {sitzung.dauer_s}")
    zeilen.append(f"app_version: {formatiere_yaml_wert(sitzung.app_version)}")
    zeilen.append("---")

    start_anzeige = _formatiere_start_ueberschrift(sitzung.start)
    zeilen.append("")
    zeilen.append(f"# Sitzung: {sitzung.quiz_titel}, {start_anzeige}")
    hat_bewertbare_karten = any(
        a.typ == "karte" and (sitzung.modus == "klausur" or a.antwort_text is not None)
        for a in sitzung.antworten
    )
    ziel_text = (
        "alle Antworten mit `typ: frei` sowie beantwortete `typ: karte`"
        if hat_bewertbare_karten
        else "alle Antworten mit `typ: frei`"
    )

    zeilen.append("")
    zeilen.append("> [!info] Für Claude")
    zeilen.append(
        f"> Bewerte {ziel_text} (MC ist bereits automatisch ausgewertet, "
        "dient als Kontext). Schreibe das Ergebnis im Format `lernapp: bewertung` nach "
        f"`bewertungen/{sitzung.sitzung_id}.md`. Verwende nur Antwort-IDs und Fehlertypen "
        "aus `fehlertypen.md`."
    )

    for antwort in sitzung.antworten:
        zeilen.append("")
        zeilen.append(f"## {antwort.antwort_id}")
        zeilen.append(f"- frage_id: {antwort.frage_id}")
        zeilen.append(f"- typ: {antwort.typ}")
        if antwort.tags:
            zeilen.append(f"- tags: {', '.join(antwort.tags)}")
        zeilen.append(f"- max_punkte: {formatiere_zahl(antwort.max_punkte)}")
        if antwort.fundstelle is not None:
            zeilen.append(f"- fundstelle: {antwort.fundstelle}")
        if antwort.gewaehlt:
            zeilen.append(f"- gewaehlt: {', '.join(antwort.gewaehlt)}")
        if antwort.richtig:
            zeilen.append(f"- richtig: {', '.join(antwort.richtig)}")
        if antwort.ergebnis is not None:
            zeilen.append(f"- ergebnis: {antwort.ergebnis}")
        if antwort.geraten:
            zeilen.append("- geraten: ja")
        if antwort.selbst is not None:
            zeilen.append(f"- selbst: {antwort.selbst}")
        if antwort.dauer_s is not None:
            zeilen.append(f"- dauer_s: {antwort.dauer_s}")

        zeilen.append("")
        zeilen.append("### Frage")
        zeilen.append(antwort.frage_kopie_md)

        if antwort.typ == "frei" or (
            antwort.typ == "karte"
            and (sitzung.modus == "klausur" or antwort.antwort_text is not None)
        ):
            zeilen.append("")
            zeilen.append("### Antwort")
            zeilen.append(kodiere_antwort_zitat(antwort.antwort_text))

        if antwort.musterloesung_md is not None:
            zeilen.append("")
            zeilen.append("### Musterlösung")
            zeilen.append(antwort.musterloesung_md)

        if antwort.bewertungskriterien_md is not None:
            zeilen.append("")
            zeilen.append("### Bewertungskriterien")
            zeilen.append(antwort.bewertungskriterien_md)

    if sitzung.gemeldet:
        zeilen.append("")
        zeilen.append("## Gemeldete Fragen")
        for meldung in sitzung.gemeldet:
            if meldung.grund:
                zeilen.append(f"- {meldung.frage_id} ({meldung.grund}): {meldung.kommentar}")
            else:
                zeilen.append(f"- {meldung.frage_id}: {meldung.kommentar}")

    if sitzung.antworten:
        mc_antworten = [a for a in sitzung.antworten if a.typ == "mc"]
        frei_antworten = [a for a in sitzung.antworten if a.typ == "frei"]
        karte_antworten = [a for a in sitzung.antworten if a.typ == "karte"]

        zeilen.append("")
        zeilen.append("## Statistik")
        if mc_antworten:
            mc_richtig = sum(1 for a in mc_antworten if a.ergebnis == "richtig")
            zeilen.append(f"- MC: {mc_richtig} / {len(mc_antworten)} richtig")
        if frei_antworten:
            einheit = "Antwort" if len(frei_antworten) == 1 else "Antworten"
            zeilen.append(
                f"- Freitext: {len(frei_antworten)} {einheit}, wartet auf Bewertung"
            )
        if karte_antworten:
            zeilen.append(f"- Karteikarten: {len(karte_antworten)}")

    return "\n".join(zeilen) + "\n"
