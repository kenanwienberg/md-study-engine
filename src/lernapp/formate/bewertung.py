"""Fehlertoleranter Parser fuer Bewertungsdateien von Claude (Abschnitt 10)."""

from __future__ import annotations

import re
from pathlib import Path

from lernapp.formate.gemeinsam import (
    FormatException,
    FormatFehler,
    bereinige_inline_deko,
    parse_eigenschaft,
    parse_frontmatter,
    parse_punkte_wert,
    parse_tags_liste,
    pruefe_format_version,
    wert_als_iso_string,
    zerlege_abschnitte,
)
from lernapp.formate.modelle import (
    Bewertung,
    BewertungsEintrag,
    Empfehlung,
    FehlertypenKatalog,
    FragenKorrektur,
    Meldung,
    NeuerFehlertypVorschlag,
    Sitzung,
)

EMPFEHLUNG_MUSTER = re.compile(r"^(?:\d+[.)]|-|\*)\s+(.*)$")
BACKTICK_TAG_AM_ENDE_MUSTER = re.compile(r"(?:\s+`([^`]+)`)+$")
EINZEL_BACKTICK_MUSTER = re.compile(r"`([^`]+)`")
LISTE_DOPPELPUNKT_MUSTER = re.compile(r"^- ([^:]+?):\s*(.*)$")


def _extrahiere_empfehlung(zeile: str) -> Empfehlung | None:
    match = EMPFEHLUNG_MUSTER.match(zeile.strip())
    if not match:
        return None
    rohtext = match.group(1).strip()
    if not rohtext:
        return None

    tags: list[str] = []
    tag_block = BACKTICK_TAG_AM_ENDE_MUSTER.search(rohtext)
    if tag_block:
        tags = [t.strip() for t in EINZEL_BACKTICK_MUSTER.findall(tag_block.group(0)) if t.strip()]
        text = rohtext[: tag_block.start()].strip()
    else:
        text = rohtext
    return Empfehlung(text=text, tags=tags)


def parse_bewertung(
    text: str,
    pfad: Path | None = None,
    sitzung: Sitzung | None = None,
    katalog: FehlertypenKatalog | None = None,
) -> Bewertung:
    """Parst eine Bewertungsdatei fehlertolerant nach Abschnitt 10.3.

    Strukturelle Frontmatter-Fehler fuehren zu einer FormatException; fehlerhafte
    einzelne Antworteintraege werden uebersprungen und als Meldung gesammelt.
    """
    fm, koerper = parse_frontmatter(text, pfad=pfad)
    fehler: list[FormatFehler] = []

    if fm.get("lernapp") != "bewertung":
        fehler.append(
            FormatFehler(
                f"Frontmatter muss 'lernapp: bewertung' enthalten (gefunden: {fm.get('lernapp')!r}).",
                pfad,
                2,
            )
        )

    fmt_version, fmt_fehler = pruefe_format_version(fm, pfad=pfad)
    fehler.extend(fmt_fehler)

    sitzung_id_raw = fm.get("sitzung_id")
    sitzung_id = str(sitzung_id_raw).strip() if sitzung_id_raw is not None else ""
    if not sitzung_id:
        fehler.append(FormatFehler("Pflichtfeld 'sitzung_id' im Frontmatter fehlt.", pfad, 2))

    datum_raw = fm.get("datum")
    datum = wert_als_iso_string(datum_raw) if datum_raw is not None else ""
    if not datum:
        fehler.append(FormatFehler("Pflichtfeld 'datum' im Frontmatter fehlt.", pfad, 2))

    if fehler:
        raise FormatException(fehler)

    bewertet_von = (
        str(fm["bewertet_von"]).strip() or None if fm.get("bewertet_von") is not None else None
    )

    _, abschnitte = zerlege_abschnitte(koerper)

    gesamt_md: str | None = None
    gesamt_punkte_text: str | None = None
    eintraege: dict[str, BewertungsEintrag] = {}
    empfehlungen: list[Empfehlung] = []
    fragenkorrekturen: list[FragenKorrektur] = []
    neue_fehlertypen: list[NeuerFehlertypVorschlag] = []
    meldungen: list[Meldung] = []

    for abschnitt in abschnitte:
        ueberschrift_roh = abschnitt.ueberschrift.strip()
        ueberschrift_sauber = bereinige_inline_deko(ueberschrift_roh)
        schluessel_lower = ueberschrift_sauber.lower()

        if schluessel_lower == "gesamt":
            prosa: list[str] = []
            for _, zeile in abschnitt.kopf_zeilen:
                eig = parse_eigenschaft(zeile, tolerant=True)
                if eig and eig[0] == "punkte":
                    gesamt_punkte_text = eig[1]
                else:
                    prosa.append(zeile)
            while prosa and prosa[0].strip() == "":
                prosa.pop(0)
            while prosa and prosa[-1].strip() == "":
                prosa.pop()
            gesamt_md = "\n".join(prosa) if prosa else None
            continue

        if schluessel_lower == "empfehlungen":
            for _, zeile in abschnitt.kopf_zeilen:
                if zeile.strip() == "":
                    continue
                emp = _extrahiere_empfehlung(zeile)
                if emp is not None:
                    empfehlungen.append(emp)
            continue

        if schluessel_lower == "fragenkorrekturen":
            for _, zeile in abschnitt.kopf_zeilen:
                match = LISTE_DOPPELPUNKT_MUSTER.match(zeile.strip())
                if match:
                    fid = bereinige_inline_deko(match.group(1))
                    hinweis = match.group(2).strip()
                    if fid and hinweis:
                        fragenkorrekturen.append(FragenKorrektur(frage_id=fid, hinweis=hinweis))
            continue

        if schluessel_lower == "neue fehlertypen":
            for _, zeile in abschnitt.kopf_zeilen:
                match = LISTE_DOPPELPUNKT_MUSTER.match(zeile.strip())
                if match:
                    kuerzel = bereinige_inline_deko(match.group(1))
                    beschr = match.group(2).strip()
                    if kuerzel and beschr:
                        neue_fehlertypen.append(
                            NeuerFehlertypVorschlag(kuerzel=kuerzel, beschreibung=beschr)
                        )
            continue

        # Sonst: Antwort-Abschnitt ## <Antwort-ID>
        antwort_id = ueberschrift_sauber
        punkte: float | None = None
        punkte_ungueltig = False
        fehlertypen: list[str] = []

        for z_nr, zeile in abschnitt.kopf_zeilen:
            if zeile.strip() == "":
                continue
            eig = parse_eigenschaft(zeile, tolerant=True)
            if eig is None:
                continue
            key, val = eig
            if key == "punkte":
                parsed_p = parse_punkte_wert(val)
                if parsed_p is None or parsed_p < 0:
                    punkte_ungueltig = True
                    meldungen.append(
                        Meldung(
                            art="punkte_ungueltig",
                            nachricht=f"Ungueltige Punkteangabe '{val}' – Eintrag uebersprungen.",
                            zeile=z_nr,
                            antwort_id=antwort_id,
                            pfad=pfad,
                        )
                    )
                else:
                    punkte = parsed_p
            elif key == "fehlertypen":
                fehlertypen = parse_tags_liste(val)

        if punkte_ungueltig:
            continue

        feedback_md = ""
        for ua in abschnitt.unterabschnitte:
            if bereinige_inline_deko(ua.ueberschrift).lower() == "feedback":
                feedback_md = ua.inhalt()
                break

        eintraege[antwort_id] = BewertungsEintrag(
            antwort_id=antwort_id,
            punkte=punkte,
            fehlertypen=fehlertypen,
            feedback_md=feedback_md,
            zeile=abschnitt.zeile,
        )

    bewertung = Bewertung(
        sitzung_id=sitzung_id,
        datum=datum,
        bewertet_von=bewertet_von,
        format_version=fmt_version,
        gesamt_md=gesamt_md,
        gesamt_punkte_text=gesamt_punkte_text,
        eintraege=eintraege,
        empfehlungen=empfehlungen,
        fragenkorrekturen=fragenkorrekturen,
        neue_fehlertypen=neue_fehlertypen,
        meldungen=meldungen,
        pfad=pfad,
    )

    if sitzung is not None or katalog is not None:
        return pruefe_bewertung(bewertung, sitzung=sitzung, katalog=katalog)
    return bewertung


def pruefe_bewertung(
    bewertung: Bewertung,
    sitzung: Sitzung | None = None,
    katalog: FehlertypenKatalog | None = None,
) -> Bewertung:
    """Prueft eine geparste Bewertung gegen Sitzung und Fehlertypen-Katalog (Abschnitt 10.3).

    Ungueltige Eintraege (unbekannte Antwort-ID, fehlende Punkte bei frei, Punkte > max_punkte)
    werden uebersprungen und als Meldung festgehalten. Unbekannte Fehlertypen bleiben erhalten,
    werden aber als 'nicht im Katalog' markiert.
    """
    neue_meldungen = list(bewertung.meldungen)
    gueltige_eintraege: dict[str, BewertungsEintrag] = {}

    antworten_map = (
        {a.antwort_id: a for a in sitzung.antworten} if sitzung is not None else None
    )

    if sitzung is not None and bewertung.sitzung_id != sitzung.sitzung_id:
        neue_meldungen.append(
            Meldung(
                art="sitzung_id_abweichung",
                nachricht=(
                    f"sitzung_id '{bewertung.sitzung_id}' passt nicht zur Sitzung "
                    f"'{sitzung.sitzung_id}'."
                ),
                zeile=2,
                pfad=bewertung.pfad,
            )
        )

    for antwort_id, eintrag in bewertung.eintraege.items():
        punkte = eintrag.punkte

        if antworten_map is not None:
            if antwort_id not in antworten_map:
                neue_meldungen.append(
                    Meldung(
                        art="unbekannte_antwort_id",
                        nachricht=f"Unbekannte Antwort-ID '{antwort_id}' – Eintrag uebersprungen.",
                        zeile=eintrag.zeile,
                        antwort_id=antwort_id,
                        pfad=bewertung.pfad,
                    )
                )
                continue

            antwort = antworten_map[antwort_id]
            if antwort.typ == "mc":
                # Punkte bei MC werden von der App bestimmt, Claudes Wert ignoriert (10.1 Nr. 5)
                punkte = None
            else:
                if punkte is None:
                    neue_meldungen.append(
                        Meldung(
                            art="punkte_fehlen",
                            nachricht=(
                                f"Fehlende Punkte bei Antwort '{antwort_id}' "
                                f"(typ: {antwort.typ}) – Eintrag uebersprungen."
                            ),
                            zeile=eintrag.zeile,
                            antwort_id=antwort_id,
                            pfad=bewertung.pfad,
                        )
                    )
                    continue
                if punkte < 0 or punkte > antwort.max_punkte:
                    neue_meldungen.append(
                        Meldung(
                            art="punkte_ungueltig",
                            nachricht=(
                                f"Ungueltige Punkte {punkte:g} (erlaubt: 0 bis "
                                f"{antwort.max_punkte:g}) – Eintrag uebersprungen."
                            ),
                            zeile=eintrag.zeile,
                            antwort_id=antwort_id,
                            pfad=bewertung.pfad,
                        )
                    )
                    continue

        unbekannte_ft: list[str] = []
        if katalog is not None:
            for ft in eintrag.fehlertypen:
                if ft not in katalog:
                    unbekannte_ft.append(ft)
                    neue_meldungen.append(
                        Meldung(
                            art="unbekannter_fehlertyp",
                            nachricht=f"Fehlertyp '{ft}' ist nicht im Katalog.",
                            zeile=eintrag.zeile,
                            antwort_id=antwort_id,
                            pfad=bewertung.pfad,
                        )
                    )

        gueltige_eintraege[antwort_id] = BewertungsEintrag(
            antwort_id=antwort_id,
            punkte=punkte,
            fehlertypen=list(eintrag.fehlertypen),
            unbekannte_fehlertypen=unbekannte_ft,
            feedback_md=eintrag.feedback_md,
            zeile=eintrag.zeile,
        )

    return Bewertung(
        sitzung_id=bewertung.sitzung_id,
        datum=bewertung.datum,
        bewertet_von=bewertung.bewertet_von,
        format_version=bewertung.format_version,
        gesamt_md=bewertung.gesamt_md,
        gesamt_punkte_text=bewertung.gesamt_punkte_text,
        eintraege=gueltige_eintraege,
        empfehlungen=list(bewertung.empfehlungen),
        fragenkorrekturen=list(bewertung.fragenkorrekturen),
        neue_fehlertypen=list(bewertung.neue_fehlertypen),
        meldungen=neue_meldungen,
        pfad=bewertung.pfad,
    )
