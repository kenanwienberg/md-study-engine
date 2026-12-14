"""Auswertung ueber alle Sitzungen und Erzeugung von auswertung.md (Abschnitt 12)."""

from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from lernapp.formate.gemeinsam import formatiere_zahl
from lernapp.formate.modelle import (
    Antwort,
    Bewertung,
    Empfehlung,
    FragenKorrektur,
    GemeldeteFrage,
    Meldung,
    NeuerFehlertypVorschlag,
    Sitzung,
)
from lernapp.speicher import Bestand


@dataclass(frozen=True)
class SitzungZusammenfassung:
    sitzung_id: str
    quiz_id: str
    quiz_titel: str
    datum: str
    status: str
    bewertet: bool
    erreicht: float
    max_punkte: float
    quote: float | None


@dataclass(frozen=True)
class FehlertypStatistik:
    kuerzel: str
    beschreibung: str
    im_katalog: bool
    anzahl_gesamt: int
    anzahl_30t: int
    anteil: float
    trend: str
    letztes_vorkommen: str


@dataclass(frozen=True)
class TagStatistik:
    tag: str
    antworten: int
    punkte_erreicht: float
    punkte_max: float
    punktequote: float
    mc_gesamt: int
    mc_falsch: int
    mc_fehlerquote: float | None
    fehler_anteil: float
    haeufigster_fehlertyp: str | None
    schwaeche: float


@dataclass(frozen=True)
class OffeneEmpfehlung:
    datum: str
    sitzung_id: str
    empfehlung: Empfehlung


@dataclass(frozen=True)
class SchwacheFrage:
    frage_id: str
    anzahl_falsch: int
    zuletzt: str


@dataclass
class AuswertungDaten:
    anzahl_sitzungen: int = 0
    anzahl_bewertet: int = 0
    anzahl_unbewertet: int = 0
    anzahl_in_bearbeitung: int = 0
    gesamt_erreicht: float = 0.0
    gesamt_max: float = 0.0
    gesamt_quote: float | None = None
    letzte_sitzungen: list[SitzungZusammenfassung] = field(default_factory=list)
    fehlertypen: list[FehlertypStatistik] = field(default_factory=list)
    themen: list[TagStatistik] = field(default_factory=list)
    offene_empfehlungen: list[OffeneEmpfehlung] = field(default_factory=list)
    mehrfach_falsche_fragen: list[SchwacheFrage] = field(default_factory=list)
    unbewertete_sitzungen: list[Sitzung] = field(default_factory=list)
    probleme: list[str] = field(default_factory=list)
    gemeldete_fragen: list[tuple[str, GemeldeteFrage]] = field(default_factory=list)
    fragenkorrekturen: list[tuple[str, FragenKorrektur]] = field(default_factory=list)
    neue_fehlertypen: list[tuple[str, NeuerFehlertypVorschlag]] = field(default_factory=list)


def _datum_aus_iso(text: str | None) -> dt.date | None:
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def braucht_claude_bewertung(sitzung: Sitzung) -> bool:
    """Prueft, ob eine Sitzung Freitext- oder beantwortete Karteikarten-Aufgaben enthaelt."""
    return any(
        a.typ == "frei"
        or (a.typ == "karte" and (sitzung.modus == "klausur" or a.antwort_text is not None))
        for a in sitzung.antworten
    )


def ist_sitzung_bewertet(sitzung: Sitzung, bewertungen: dict[str, Bewertung]) -> bool:
    if sitzung.status != "abgegeben":
        return False
    if sitzung.sitzung_id in bewertungen:
        return True
    # Reine MC-Sitzungen sind mit Abgabe vollstaendig ausgewertet
    return not braucht_claude_bewertung(sitzung)


def _antwort_punkte(
    antwort: Antwort, bewertung: Bewertung | None
) -> tuple[float | None, list[str]]:
    """Liefert (erreichte_punkte_oder_None, fehlertypen) fuer eine einzelne Antwort."""
    eintrag = bewertung.eintraege.get(antwort.antwort_id) if bewertung is not None else None
    fehlertypen = list(eintrag.fehlertypen) if eintrag is not None else []

    if antwort.typ == "mc":
        if antwort.ergebnis == "richtig":
            return antwort.max_punkte, fehlertypen
        if antwort.ergebnis == "falsch":
            return 0.0, fehlertypen
        return None, fehlertypen

    if eintrag is not None and eintrag.punkte is not None:
        return eintrag.punkte, fehlertypen
    return None, fehlertypen


def berechne_sitzung_punkte(
    sitzung: Sitzung, bewertung: Bewertung | None
) -> tuple[float, float, float | None]:
    """Berechnet (erreicht, max_punkte, quote) ueber alle gewerteten Antworten einer Sitzung."""
    erreicht = 0.0
    max_p = 0.0
    for antwort in sitzung.antworten:
        p, _ = _antwort_punkte(antwort, bewertung)
        if p is not None:
            erreicht += p
            max_p += antwort.max_punkte
    quote = (erreicht / max_p) if max_p > 0 else None
    return erreicht, max_p, quote


def berechne_auswertung(
    bestand: Bestand, heute: dt.date | None = None
) -> AuswertungDaten:
    """Berechnet alle Kennzahlen nach Abschnitt 12 rein aus den geladenen Dateien."""
    ergebnis = AuswertungDaten()
    sitzungen_liste = list(bestand.sitzungen.values())
    ergebnis.anzahl_sitzungen = len(sitzungen_liste)

    # Referenzdatum fuer 30-Tage-Fenster
    if heute is None:
        alle_daten = [
            d
            for d in (
                [_datum_aus_iso(b.datum) for b in bestand.bewertungen.values()]
                + [_datum_aus_iso(s.abgabe or s.start) for s in sitzungen_liste]
            )
            if d is not None
        ]
        heute = max(alle_daten) if alle_daten else dt.date.today()
    grenze_30t = heute - dt.timedelta(days=30)

    # 1. Sitzungs-Ueberblick & unbewertete Sitzungen
    abgegebene_zusammenfassungen: list[SitzungZusammenfassung] = []

    for sitzung in sitzungen_liste:
        bew = bestand.bewertungen.get(sitzung.sitzung_id)
        if sitzung.status == "in_bearbeitung":
            ergebnis.anzahl_in_bearbeitung += 1
        elif ist_sitzung_bewertet(sitzung, bestand.bewertungen):
            ergebnis.anzahl_bewertet += 1
            err, mx, quote = berechne_sitzung_punkte(sitzung, bew)
            ergebnis.gesamt_erreicht += err
            ergebnis.gesamt_max += mx
            abgegebene_zusammenfassungen.append(
                SitzungZusammenfassung(
                    sitzung_id=sitzung.sitzung_id,
                    quiz_id=sitzung.quiz_id,
                    quiz_titel=sitzung.quiz_titel,
                    datum=(sitzung.abgabe or sitzung.start)[:10],
                    status=sitzung.status,
                    bewertet=True,
                    erreicht=err,
                    max_punkte=mx,
                    quote=quote,
                )
            )
        else:
            ergebnis.anzahl_unbewertet += 1
            ergebnis.unbewertete_sitzungen.append(sitzung)
            err, mx, quote = berechne_sitzung_punkte(sitzung, bew)
            abgegebene_zusammenfassungen.append(
                SitzungZusammenfassung(
                    sitzung_id=sitzung.sitzung_id,
                    quiz_id=sitzung.quiz_id,
                    quiz_titel=sitzung.quiz_titel,
                    datum=(sitzung.abgabe or sitzung.start)[:10],
                    status=sitzung.status,
                    bewertet=False,
                    erreicht=err,
                    max_punkte=mx,
                    quote=quote,
                )
            )

        for meldung in sitzung.gemeldet:
            ergebnis.gemeldete_fragen.append((sitzung.sitzung_id, meldung))

    if ergebnis.gesamt_max > 0:
        ergebnis.gesamt_quote = ergebnis.gesamt_erreicht / ergebnis.gesamt_max
    ergebnis.letzte_sitzungen = abgegebene_zusammenfassungen[:5]

    # 2. Fehlertypen-Statistik
    ft_gesamt: Counter[str] = Counter()
    ft_30t: Counter[str] = Counter()
    ft_davor: Counter[str] = Counter()
    ft_zuletzt: dict[str, str] = {}

    for sitzung_id, bew in bestand.bewertungen.items():
        bew_datum = _datum_aus_iso(bew.datum)
        datum_str = bew.datum[:10]
        for eintrag in bew.eintraege.values():
            for ft in eintrag.fehlertypen:
                ft_gesamt[ft] += 1
                if bew_datum is not None and bew_datum >= grenze_30t:
                    ft_30t[ft] += 1
                else:
                    ft_davor[ft] += 1
                if ft not in ft_zuletzt or datum_str > ft_zuletzt[ft]:
                    ft_zuletzt[ft] = datum_str

        for fk in bew.fragenkorrekturen:
            ergebnis.fragenkorrekturen.append((sitzung_id, fk))
        for nf in bew.neue_fehlertypen:
            ergebnis.neue_fehlertypen.append((sitzung_id, nf))
        for m in bew.meldungen:
            ergebnis.probleme.append(str(m))

    summe_ft = sum(ft_gesamt.values())
    for kuerzel, anzahl in sorted(ft_gesamt.items(), key=lambda kv: (-kv[1], kv[0])):
        kat_eintrag = bestand.katalog.get(kuerzel)
        n_30 = ft_30t[kuerzel]
        n_vor = ft_davor[kuerzel]
        if n_vor == 0 and n_30 > 0:
            trend = "neu"
        elif n_30 > n_vor:
            trend = "↑"
        elif n_30 < n_vor:
            trend = "↓"
        else:
            trend = "→"
        ergebnis.fehlertypen.append(
            FehlertypStatistik(
                kuerzel=kuerzel,
                beschreibung=(
                    kat_eintrag.beschreibung if kat_eintrag is not None else "nicht im Katalog"
                ),
                im_katalog=kat_eintrag is not None,
                anzahl_gesamt=anzahl,
                anzahl_30t=n_30,
                anteil=(anzahl / summe_ft) if summe_ft > 0 else 0.0,
                trend=trend,
                letztes_vorkommen=ft_zuletzt.get(kuerzel, ""),
            )
        )

    # 3. Schwaechste Themen (Tags mit >= 3 gewerteten Antworten) & mehrfach falsche Fragen
    tag_daten: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "antworten": 0,
            "erreicht": 0.0,
            "max": 0.0,
            "mc_gesamt": 0,
            "mc_falsch": 0,
            "mit_fehler": 0,
            "fehlertypen": Counter(),
        }
    )
    frage_falsch: Counter[str] = Counter()
    frage_zuletzt: dict[str, str] = {}

    for sitzung in sitzungen_liste:
        if sitzung.status != "abgegeben":
            continue
        bew = bestand.bewertungen.get(sitzung.sitzung_id)
        datum_str = (sitzung.abgabe or sitzung.start)[:10]

        for antwort in sitzung.antworten:
            p, fts = _antwort_punkte(antwort, bew)
            if p is None:
                continue

            ist_schwach = (
                (antwort.typ == "mc" and antwort.ergebnis == "falsch")
                or (
                    antwort.typ != "mc"
                    and antwort.max_punkte > 0
                    and (p / antwort.max_punkte) < 0.5
                )
            )
            if ist_schwach:
                frage_falsch[antwort.frage_id] += 1
                if (
                    antwort.frage_id not in frage_zuletzt
                    or datum_str > frage_zuletzt[antwort.frage_id]
                ):
                    frage_zuletzt[antwort.frage_id] = datum_str

            for tag in antwort.tags:
                d = tag_daten[tag]
                d["antworten"] += 1
                d["erreicht"] += p
                d["max"] += antwort.max_punkte
                if antwort.typ == "mc":
                    d["mc_gesamt"] += 1
                    if antwort.ergebnis == "falsch":
                        d["mc_falsch"] += 1
                if fts:
                    d["mit_fehler"] += 1
                    for ft in fts:
                        d["fehlertypen"][ft] += 1

    for tag, d in tag_daten.items():
        if d["antworten"] < 3 or d["max"] <= 0:
            continue
        punktequote = d["erreicht"] / d["max"]
        fehler_anteil = d["mit_fehler"] / d["antworten"]
        schwaeche = 0.6 * (1.0 - punktequote) + 0.4 * fehler_anteil
        mc_quote = (d["mc_falsch"] / d["mc_gesamt"]) if d["mc_gesamt"] > 0 else None
        top_ft = d["fehlertypen"].most_common(1)[0][0] if d["fehlertypen"] else None
        ergebnis.themen.append(
            TagStatistik(
                tag=tag,
                antworten=d["antworten"],
                punkte_erreicht=d["erreicht"],
                punkte_max=d["max"],
                punktequote=punktequote,
                mc_gesamt=d["mc_gesamt"],
                mc_falsch=d["mc_falsch"],
                mc_fehlerquote=mc_quote,
                fehler_anteil=fehler_anteil,
                haeufigster_fehlertyp=top_ft,
                schwaeche=schwaeche,
            )
        )
    ergebnis.themen.sort(key=lambda t: (-t.schwaeche, t.tag))

    for fid, anzahl in sorted(frage_falsch.items(), key=lambda kv: (-kv[1], kv[0])):
        if anzahl >= 2:
            ergebnis.mehrfach_falsche_fragen.append(
                SchwacheFrage(
                    frage_id=fid,
                    anzahl_falsch=anzahl,
                    zuletzt=frage_zuletzt.get(fid, ""),
                )
            )

    # 4. Offene Empfehlungen aus den letzten 3 Bewertungen
    sortierte_bew = sorted(
        bestand.bewertungen.values(),
        key=lambda b: (b.datum, b.sitzung_id),
        reverse=True,
    )
    for bew in sortierte_bew[:3]:
        for emp in bew.empfehlungen:
            ergebnis.offene_empfehlungen.append(
                OffeneEmpfehlung(datum=bew.datum[:10], sitzung_id=bew.sitzung_id, empfehlung=emp)
            )

    # 5. Weitere Probleme beim Einlesen
    for fehler in (
        bestand.katalog_fehler
        + bestand.quiz_fehler
        + bestand.sitzung_fehler
        + bestand.bewertung_fehler
    ):
        ergebnis.probleme.append(str(fehler))
    for konflikt_pfad in bestand.konflikt_dateien:
        ergebnis.probleme.append(
            f"Google-Drive-Konfliktdatei erkannt und ignoriert: {konflikt_pfad.name}"
        )

    return ergebnis


def _prozent(wert: float | None) -> str:
    if wert is None:
        return "–"
    return f"{round(wert * 100)} %"


def schreibe_auswertung_md(daten: AuswertungDaten) -> str:
    """Erzeugt auswertung.md deterministisch im Obsidian-kompatiblen Markdown (Abschnitt 12)."""
    zeilen: list[str] = [
        "---",
        "lernapp: auswertung",
        "format: 1",
        "---",
        "",
        "# Lern-App – Auswertung",
        "",
        "## 1. Überblick",
        f"- Sitzungen gesamt: {daten.anzahl_sitzungen} "
        f"(bewertet: {daten.anzahl_bewertet}, wartet auf Bewertung: {daten.anzahl_unbewertet}, "
        f"in Bearbeitung: {daten.anzahl_in_bearbeitung})",
        f"- Gesamtpunktequote: {_prozent(daten.gesamt_quote)} "
        f"({formatiere_zahl(daten.gesamt_erreicht)} / {formatiere_zahl(daten.gesamt_max)} P.)",
    ]

    if daten.letzte_sitzungen:
        zeilen.append("")
        zeilen.append("### Letzte Sitzungen")
        zeilen.append("| Datum | Sitzung | Quiz | Status | Punkte | Quote |")
        zeilen.append("|---|---|---|---|---|---|")
        for s in daten.letzte_sitzungen:
            status_text = "bewertet" if s.bewertet else "wartet auf Bewertung"
            punkte_text = (
                f"{formatiere_zahl(s.erreicht)} / {formatiere_zahl(s.max_punkte)}"
                if s.max_punkte > 0
                else "–"
            )
            zeilen.append(
                f"| {s.datum} | `{s.sitzung_id}` | {s.quiz_titel} | {status_text} "
                f"| {punkte_text} | {_prozent(s.quote)} |"
            )

    zeilen.append("")
    zeilen.append("## 2. Fehlertypen")
    if daten.fehlertypen:
        zeilen.append("| Kürzel | Beschreibung | 30 Tage | Gesamt | Anteil | Trend | Zuletzt |")
        zeilen.append("|---|---|---:|---:|---:|:---:|---|")
        for ft in daten.fehlertypen:
            beschr = ft.beschreibung if ft.im_katalog else f"_{ft.beschreibung}_"
            zeilen.append(
                f"| `{ft.kuerzel}` | {beschr} | {ft.anzahl_30t} | {ft.anzahl_gesamt} "
                f"| {_prozent(ft.anteil)} | {ft.trend} | {ft.letztes_vorkommen} |"
            )
    else:
        zeilen.append("_Noch keine Fehlertypen erfasst._")

    zeilen.append("")
    zeilen.append("## 3. Schwächste Themen (Tags mit ≥ 3 Antworten)")
    if daten.themen:
        zeilen.append("| Tag | Antworten | Punktequote | MC-Fehlerquote | Häufigster Fehlertyp | Schwäche |")
        zeilen.append("|---|---:|---:|---:|---|---:|")
        for t in daten.themen:
            top_ft = f"`{t.haeufigster_fehlertyp}`" if t.haeufigster_fehlertyp else "–"
            zeilen.append(
                f"| `{t.tag}` | {t.antworten} | {_prozent(t.punktequote)} "
                f"| {_prozent(t.mc_fehlerquote)} | {top_ft} | {t.schwaeche:.2f} |"
            )
    else:
        zeilen.append("_Noch kein Tag mit mindestens 3 gewerteten Antworten._")

    zeilen.append("")
    zeilen.append("## 4. Offene Empfehlungen (letzte 3 Bewertungen)")
    if daten.offene_empfehlungen:
        for idx, oe in enumerate(daten.offene_empfehlungen, start=1):
            tag_suffix = (
                " " + " ".join(f"`{t}`" for t in oe.empfehlung.tags)
                if oe.empfehlung.tags
                else ""
            )
            zeilen.append(f"{idx}. ({oe.datum}) {oe.empfehlung.text}{tag_suffix}")
    else:
        zeilen.append("_Noch keine Empfehlungen vorhanden._")

    zeilen.append("")
    zeilen.append("## 5. Fragen, die mehrfach falsch waren")
    if daten.mehrfach_falsche_fragen:
        zeilen.append("| Frage-ID | Anzahl falsch/schwach | Zuletzt |")
        zeilen.append("|---|---:|---|")
        for f in daten.mehrfach_falsche_fragen:
            zeilen.append(f"| `{f.frage_id}` | {f.anzahl_falsch} | {f.zuletzt} |")
    else:
        zeilen.append("_Keine Frage war bisher mehrfach falsch._")

    zeilen.append("")
    zeilen.append("## 6. Unbewertete Sitzungen")
    if daten.unbewertete_sitzungen:
        for s in daten.unbewertete_sitzungen:
            zeilen.append(f"- `sitzungen/{s.sitzung_id}.md` ({s.quiz_titel})")
    else:
        zeilen.append("_Alle abgegebenen Sitzungen sind bewertet._")

    zeilen.append("")
    zeilen.append("## 7. Probleme beim Einlesen und Gemeldete Fragen")
    hat_punkt7 = False
    if daten.probleme:
        hat_punkt7 = True
        zeilen.append("### Probleme beim Einlesen")
        for p in daten.probleme:
            zeilen.append(f"- {p}")
    if daten.gemeldete_fragen:
        hat_punkt7 = True
        zeilen.append("### Gemeldete Fragen")
        for sid, gm in daten.gemeldete_fragen:
            grund = f" ({gm.grund})" if gm.grund else ""
            zeilen.append(f"- `{gm.frage_id}`{grund} in `{sid}`: {gm.kommentar}")
    if daten.fragenkorrekturen:
        hat_punkt7 = True
        zeilen.append("### Fragenkorrekturen (von Claude)")
        for sid, fk in daten.fragenkorrekturen:
            zeilen.append(f"- `{fk.frage_id}` (aus `{sid}`): {fk.hinweis}")
    if daten.neue_fehlertypen:
        hat_punkt7 = True
        zeilen.append("### Vorgeschlagene neue Fehlertypen")
        for sid, nf in daten.neue_fehlertypen:
            zeilen.append(f"- `{nf.kuerzel}` (aus `{sid}`): {nf.beschreibung}")
    if not hat_punkt7:
        zeilen.append("_Keine Probleme oder offenen Meldungen._")

    return "\n".join(zeilen) + "\n"
