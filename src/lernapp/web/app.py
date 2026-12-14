"""FastAPI-Webanwendung fuer Startseite, Fragenset-Generator, Klausur, Bewertung & Auswertung."""

from __future__ import annotations

import datetime as dt
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from lernapp import __version__
from lernapp.auswertung import (
    AuswertungDaten,
    berechne_auswertung,
    berechne_sitzung_punkte,
    braucht_claude_bewertung,
    ist_sitzung_bewertet,
    schreibe_auswertung_md,
)
from lernapp.config import (
    STANDARD_PORT,
    STANDARD_ZEITZONE,
    Config,
    aktuelle_zeit_iso,
    initialisiere_datenordner,
    lade_config,
    speichere_config,
    standard_cache_ordner,
    standard_config_pfad,
)
from lernapp.formate.gemeinsam import formatiere_zahl
from lernapp.formate.modelle import Antwort, Frage, GemeldeteFrage, Quiz, Sitzung
from lernapp.formate.sitzung import erstelle_sitzung_aus_quiz
from lernapp.speicher import Bestand, Speicher
from lernapp.web.markdown_render import render_markdown, render_markdown_inline

WEB_DIR = Path(__file__).parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

MC_OPTION_ZEILE_MUSTER = re.compile(r"^([A-I])\. (.*)$")


class AntwortUpdatePayload(BaseModel):
    antwort_id: str
    antwort_text: str | None = None
    gewaehlt: list[str] = Field(default_factory=list)
    geraten: bool = False
    gemeldet_grund: str | None = None
    gemeldet_kommentar: str | None = None


class SitzungSpeichernPayload(BaseModel):
    antworten: list[AntwortUpdatePayload] = Field(default_factory=list)
    dauer_s: int | None = None
    zeit_ueberschritten_s: int | None = None


@dataclass
class QuizZeileView:
    quiz: Quiz
    ordner: str
    status_code: str  # "neu", "in_bearbeitung", "wartet", "bewertet"
    status_label: str
    letzte_sitzung_id: str | None = None
    quote_prozent: int | None = None
    punkte_text: str | None = None


@dataclass
class AppZustand:
    config_pfad: Path
    cache_ordner: Path
    config: Config
    speicher: Speicher | None = None
    auswertung: AuswertungDaten | None = None


def zerlege_mc_frage_kopie(frage_kopie_md: str) -> tuple[str, list[tuple[str, str]]]:
    """Trennt Fragetext und Optionen ('A. ...') aus Antwort.frage_kopie_md."""
    zeilen = frage_kopie_md.split("\n")
    optionen: list[tuple[str, str]] = []
    idx = len(zeilen) - 1

    while idx >= 0 and zeilen[idx].strip() == "":
        idx -= 1

    opt_rueckwaerts: list[tuple[str, str]] = []
    while idx >= 0:
        match = MC_OPTION_ZEILE_MUSTER.match(zeilen[idx])
        if not match:
            break
        opt_rueckwaerts.append((match.group(1), match.group(2)))
        idx -= 1

    if not opt_rueckwaerts:
        return frage_kopie_md, []

    optionen = list(reversed(opt_rueckwaerts))
    frage_zeilen = zeilen[: idx + 1]
    while frage_zeilen and frage_zeilen[-1].strip() == "":
        frage_zeilen.pop()
    return "\n".join(frage_zeilen), optionen


def _quiz_unterordner(quiz: Quiz, datenordner: Path) -> str:
    """Ermittelt den relativen Unterordner unterhalb von quizze/ (z. B. '3-semester/it-sicherheit')."""
    if quiz.pfad is None:
        return ""
    quiz_root = datenordner / "quizze"
    try:
        rel = quiz.pfad.parent.relative_to(quiz_root)
    except ValueError:
        return ""
    text = rel.as_posix()
    return "" if text == "." else text


def _finde_frage(bestand: Bestand, frage_id: str) -> Frage | None:
    for quiz in bestand.quizze.values():
        for frage in quiz.fragen:
            if frage.frage_id == frage_id:
                return frage
    return None


def _bereite_mc_optionen_fuer_anzeige(
    sitzung_id: str,
    antwort: Antwort,
    bestand: Bestand,
    mischen_erlauben: bool = True,
) -> tuple[str, list[tuple[str, str]]]:
    """Liefert (frage_md, [(orig_buchstabe, text), ...]) deterministisch gemischt pro Sitzung."""
    frage_md, optionen = zerlege_mc_frage_kopie(antwort.frage_kopie_md)
    if not mischen_erlauben or len(optionen) <= 1:
        return frage_md, optionen

    orig_frage = _finde_frage(bestand, antwort.frage_id)
    soll_mischen = orig_frage.mischen if orig_frage is not None else True
    if not soll_mischen:
        return frage_md, optionen

    gemischt = list(optionen)
    rng = random.Random(f"{sitzung_id}:{antwort.antwort_id}")
    rng.shuffle(gemischt)
    return frage_md, gemischt


def _sammle_schwache_frage_ids(bestand: Bestand) -> set[str]:
    """Findet Frage-IDs, die in mindestens einer abgegebenen Sitzung falsch oder <50% waren."""
    schwach: set[str] = set()
    for sitzung in bestand.sitzungen.values():
        if sitzung.status != "abgegeben":
            continue
        bew = bestand.bewertungen.get(sitzung.sitzung_id)
        for antwort in sitzung.antworten:
            if antwort.typ == "mc" and antwort.ergebnis == "falsch":
                schwach.add(antwort.frage_id)
            elif antwort.typ != "mc" and bew is not None:
                eintrag = bew.eintraege.get(antwort.antwort_id)
                if (
                    eintrag is not None
                    and eintrag.punkte is not None
                    and antwort.max_punkte > 0
                    and (eintrag.punkte / antwort.max_punkte) < 0.5
                ):
                    schwach.add(antwort.frage_id)
    return schwach


def _wende_payload_auf_sitzung_an(sitzung: Sitzung, payload: SitzungSpeichernPayload) -> None:
    """Uebernimmt laufende Eingaben aus dem Browser in das Sitzungs-Objekt."""
    antwort_map = {a.antwort_id: a for a in sitzung.antworten}
    neue_meldungen: list[GemeldeteFrage] = []

    for eintrag in payload.antworten:
        antwort = antwort_map.get(eintrag.antwort_id)
        if antwort is None:
            continue
        if antwort.typ == "mc":
            sauber = [b.strip().upper() for b in eintrag.gewaehlt if b.strip()]
            # Originalreihenfolge A..I bewahren (AK-22)
            antwort.gewaehlt = sorted(dict.fromkeys(sauber))
            antwort.geraten = bool(eintrag.geraten)
        else:
            text = eintrag.antwort_text if eintrag.antwort_text is not None else ""
            antwort.antwort_text = text if text.strip() != "" else None

        kommentar = (eintrag.gemeldet_kommentar or "").strip()
        grund = (eintrag.gemeldet_grund or "").strip() or None
        if kommentar:
            neue_meldungen.append(
                GemeldeteFrage(frage_id=antwort.frage_id, grund=grund, kommentar=kommentar)
            )

    sitzung.gemeldet = neue_meldungen
    if payload.dauer_s is not None and payload.dauer_s >= 0:
        sitzung.dauer_s = int(payload.dauer_s)
    if payload.zeit_ueberschritten_s is not None and payload.zeit_ueberschritten_s > 0:
        sitzung.zeit_ueberschritten_s = int(payload.zeit_ueberschritten_s)
    elif payload.zeit_ueberschritten_s == 0:
        sitzung.zeit_ueberschritten_s = None


def _werte_mc_aus(sitzung: Sitzung) -> None:
    """Wertet alle MC-Antworten exakt aus (AK-22: Mehrfachauswahl nur bei exakter Kombination)."""
    for antwort in sitzung.antworten:
        if antwort.typ != "mc":
            continue
        if antwort.richtig and sorted(antwort.gewaehlt) == sorted(antwort.richtig):
            antwort.ergebnis = "richtig"
        else:
            antwort.ergebnis = "falsch"


def _claude_bewertung_prompt(sitzung_id: str) -> str:
    return (
        f"Lies sitzungen/{sitzung_id}.md, fehlertypen.md und FORMAT.md. "
        "Bewerte alle Freitext- und beantworteten Karteikarten-Antworten streng nach Musterlösung "
        "und Bewertungskriterien (Klausurmaßstab: fehlende Fundstelle = Abzug). "
        "Vergib nur Fehlertypen aus fehlertypen.md; Vorschläge für neue unter „Neue Fehlertypen“. "
        "Gib unter „Empfehlungen“ 2–5 konkrete nächste Schritte mit Tags in Backticks. "
        f"Schreibe exakt im Format „lernapp: bewertung“ (FORMAT.md) nach bewertungen/{sitzung_id}.md."
    )


def _claude_naechstes_quiz_prompt() -> str:
    return (
        "Lies auswertung.md und FORMAT.md. Erstelle ein gezieltes Quiz (lernapp: quiz, format: 1), "
        "das die drei häufigsten Fehlertypen und die schwächsten Tags trainiert, und berücksichtige "
        "die offenen Empfehlungen. Speichere nach quizze/gezielt-01.md."
    )


def create_app(
    config_pfad: Path | None = None,
    cache_ordner: Path | None = None,
) -> FastAPI:
    """Erstellt die konfigurierte FastAPI-App (auch direkt fuer Tests nutzbar)."""
    eff_config_pfad = config_pfad or standard_config_pfad()
    eff_cache_ordner = cache_ordner or standard_cache_ordner()
    cfg = lade_config(eff_config_pfad)

    zustand = AppZustand(
        config_pfad=eff_config_pfad,
        cache_ordner=eff_cache_ordner,
        config=cfg,
    )

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["md"] = render_markdown
    templates.env.filters["md_inline"] = render_markdown_inline
    templates.env.filters["zahl"] = formatiere_zahl
    templates.env.filters["prozent"] = lambda v: "–" if v is None else f"{round(v * 100)} %"

    app = FastAPI(title="Lern-App", version=__version__)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.state.zustand = zustand

    def _stelle_speicher_bereit(force: bool = False) -> tuple[Speicher, Bestand, AuswertungDaten] | None:
        if zustand.config.datenordner is None:
            return None
        if (
            zustand.speicher is None
            or zustand.speicher.datenordner != zustand.config.datenordner
        ):
            zustand.speicher = Speicher(
                datenordner=zustand.config.datenordner,
                cache_ordner=zustand.cache_ordner,
                zeitzone=zustand.config.zeitzone,
            )
            force = True
        bestand = zustand.speicher.lade_alles(force=force)
        ausw = berechne_auswertung(bestand)
        zustand.speicher.schreibe_auswertung_wenn_geaendert(schreibe_auswertung_md(ausw))
        zustand.auswertung = ausw
        return zustand.speicher, bestand, ausw

    @app.get("/setup", response_class=HTMLResponse)
    def setup_seite(request: Request, hinweis: str | None = None) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "setup.html",
            {
                "config": zustand.config,
                "config_pfad": zustand.config_pfad,
                "hinweis": hinweis,
                "fehler": None,
                "aktiv": "setup",
            },
        )

    @app.post("/setup", response_class=HTMLResponse)
    def setup_speichern(
        request: Request,
        datenordner: str = Form(...),
        port: int = Form(STANDARD_PORT),
        zeitzone: str = Form(STANDARD_ZEITZONE),
    ) -> Any:
        pfad_text = datenordner.strip()
        if not pfad_text:
            return templates.TemplateResponse(
                request,
                "setup.html",
                {
                    "config": zustand.config,
                    "config_pfad": zustand.config_pfad,
                    "hinweis": None,
                    "fehler": "Bitte gib einen gültigen Pfad für den Datenordner an.",
                    "aktiv": "setup",
                },
                status_code=400,
            )

        ziel = Path(pfad_text).expanduser()
        try:
            initialisiere_datenordner(ziel)
        except OSError as exc:
            return templates.TemplateResponse(
                request,
                "setup.html",
                {
                    "config": zustand.config,
                    "config_pfad": zustand.config_pfad,
                    "hinweis": None,
                    "fehler": f"Ordner konnte nicht angelegt werden: {exc}",
                    "aktiv": "setup",
                },
                status_code=400,
            )

        zustand.config = Config(
            datenordner=ziel,
            port=port if 1 <= port <= 65535 else STANDARD_PORT,
            zeitzone=zeitzone.strip() or STANDARD_ZEITZONE,
        )
        speichere_config(zustand.config, zustand.config_pfad)
        zustand.speicher = None
        _stelle_speicher_bereit(force=True)
        return RedirectResponse(url="/?hinweis=Datenordner+eingerichtet", status_code=303)

    @app.get("/", response_class=HTMLResponse)
    def startseite(
        request: Request,
        hinweis: str | None = None,
        ordner: str | None = None,
    ) -> Any:
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            return RedirectResponse(url="/setup", status_code=303)
        speicher, bestand, ausw = paket

        aktiver_ordner = (ordner or "").strip()

        # Status je Quiz ermitteln (FA-20)
        alle_quiz_zeilen: list[QuizZeileView] = []
        alle_ordner: set[str] = set()
        alle_tags: set[str] = set()
        gesamt_fragen_pool = 0
        for quiz in sorted(bestand.quizze.values(), key=lambda q: q.titel.lower()):
            rel_ordner = _quiz_unterordner(quiz, speicher.datenordner)
            if rel_ordner:
                alle_ordner.add(rel_ordner)

            passende = [s for s in bestand.sitzungen.values() if s.quiz_id == quiz.quiz_id]
            if not passende:
                zeile = QuizZeileView(
                    quiz=quiz, ordner=rel_ordner, status_code="neu", status_label="Neu"
                )
            else:
                letzte = passende[0]
                if letzte.status == "in_bearbeitung":
                    zeile = QuizZeileView(
                        quiz=quiz,
                        ordner=rel_ordner,
                        status_code="in_bearbeitung",
                        status_label="In Bearbeitung",
                        letzte_sitzung_id=letzte.sitzung_id,
                    )
                elif ist_sitzung_bewertet(letzte, bestand.bewertungen):
                    bew = bestand.bewertungen.get(letzte.sitzung_id)
                    err, mx, quote = berechne_sitzung_punkte(letzte, bew)
                    zeile = QuizZeileView(
                        quiz=quiz,
                        ordner=rel_ordner,
                        status_code="bewertet",
                        status_label="Bewertet",
                        letzte_sitzung_id=letzte.sitzung_id,
                        quote_prozent=round(quote * 100) if quote is not None else None,
                        punkte_text=f"{formatiere_zahl(err)} / {formatiere_zahl(mx)} P.",
                    )
                else:
                    zeile = QuizZeileView(
                        quiz=quiz,
                        ordner=rel_ordner,
                        status_code="wartet",
                        status_label="Wartet auf Bewertung",
                        letzte_sitzung_id=letzte.sitzung_id,
                    )

            alle_quiz_zeilen.append(zeile)
            gesamt_fragen_pool += len(quiz.fragen)
            alle_tags.update(quiz.tags)
            for f in quiz.fragen:
                alle_tags.update(f.tags)

        if aktiver_ordner:
            quiz_zeilen = [
                z
                for z in alle_quiz_zeilen
                if z.ordner == aktiver_ordner or z.ordner.startswith(f"{aktiver_ordner}/")
            ]
        else:
            quiz_zeilen = alle_quiz_zeilen

        # Neueste Bewertung fuer Empfehlungen-Kasten (FA-21)
        neueste_bewertung = None
        if bestand.bewertungen:
            neueste_bewertung = sorted(
                bestand.bewertungen.values(),
                key=lambda b: (b.datum, b.sitzung_id),
                reverse=True,
            )[0]

        wartend = [
            {
                "sitzung": s,
                "dateiname": f"sitzungen/{s.sitzung_id}.md",
                "prompt": _claude_bewertung_prompt(s.sitzung_id),
            }
            for s in ausw.unbewertete_sitzungen
        ]

        offene_sitzungen = [
            s for s in bestand.sitzungen.values() if s.status == "in_bearbeitung"
        ]
        schwache_anzahl = len(_sammle_schwache_frage_ids(bestand))

        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "aktiv": "start",
                "config": zustand.config,
                "hinweis": hinweis,
                "quiz_zeilen": quiz_zeilen,
                "alle_ordner": sorted(alle_ordner),
                "aktiver_ordner": aktiver_ordner,
                "alle_tags": sorted(alle_tags),
                "gesamt_fragen_pool": gesamt_fragen_pool,
                "schwache_anzahl": schwache_anzahl,
                "neueste_bewertung": neueste_bewertung,
                "wartend": wartend,
                "offene_sitzungen": offene_sitzungen,
                "letzte_sitzungen": list(bestand.sitzungen.values())[:8],
                "bewertungen": bestand.bewertungen,
                "probleme": ausw.probleme,
                "auswertung": ausw,
            },
        )

    @app.post("/neu-einlesen")
    def neu_einlesen(request: Request) -> RedirectResponse:
        if zustand.config.datenordner is None:
            return RedirectResponse(url="/setup", status_code=303)
        _stelle_speicher_bereit(force=True)
        referer = request.headers.get("referer", "/")
        ziel = referer if referer.startswith(("http://127.0.0.1", "http://localhost", "/")) else "/"
        return RedirectResponse(url=ziel, status_code=303)

    @app.post("/quiz/{quiz_id}/starten")
    def quiz_starten(quiz_id: str) -> RedirectResponse:
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            return RedirectResponse(url="/setup", status_code=303)
        speicher, bestand, _ = paket
        quiz = bestand.quizze.get(quiz_id)
        if quiz is None:
            raise HTTPException(status_code=404, detail=f"Quiz '{quiz_id}' nicht gefunden.")

        sitzung_id = speicher.generiere_sitzung_id(quiz.quiz_id)
        sitzung = erstelle_sitzung_aus_quiz(
            quiz=quiz,
            sitzung_id=sitzung_id,
            start=aktuelle_zeit_iso(zustand.config.zeitzone),
            modus="klausur",
            app_version=__version__,
        )
        speicher.speichere_sitzung_drive(sitzung, neu=True)
        return RedirectResponse(url=f"/sitzung/{sitzung.sitzung_id}", status_code=303)

    @app.post("/auswahl/starten")
    def auswahl_starten(
        quiz_ids: list[str] = Form(default=[]),
        ordner_liste: list[str] = Form(default=[]),
        tags: list[str] = Form(default=[]),
        typen: list[str] = Form(default=[]),
        anzahl: int = Form(default=10),
        zeit_min: str = Form(default=""),
        nur_schwache: str | None = Form(default=None),
    ) -> RedirectResponse:
        """Stellt ein eigenes Fragenset / eine gemischte Klausur aus dem Pool zusammen."""
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            return RedirectResponse(url="/setup", status_code=303)
        speicher, bestand, _ = paket

        erlaubte_typen = set(typen) if typen else {"mc", "frei", "karte"}
        gesuchte_tags = {t.strip() for t in tags if t.strip()}
        gesuchte_quizze = {q.strip() for q in quiz_ids if q.strip()}
        gesuchte_ordner = {o.strip() for o in ordner_liste if o.strip()}
        nur_schwach_aktiv = bool(nur_schwache)
        schwache_ids = _sammle_schwache_frage_ids(bestand) if nur_schwach_aktiv else set()

        kandidaten: list[Frage] = []
        for quiz in bestand.quizze.values():
            if gesuchte_quizze and quiz.quiz_id not in gesuchte_quizze:
                continue
            if gesuchte_ordner:
                rel_ordner = _quiz_unterordner(quiz, speicher.datenordner)
                if not any(
                    rel_ordner == o or rel_ordner.startswith(f"{o}/") for o in gesuchte_ordner
                ):
                    continue
            for frage in quiz.fragen:
                if frage.typ not in erlaubte_typen:
                    continue
                if gesuchte_tags and not (gesuchte_tags & set(frage.tags)):
                    continue
                if nur_schwach_aktiv and frage.frage_id not in schwache_ids:
                    continue
                kandidaten.append(frage)

        if not kandidaten:
            msg = quote("Keine Fragen für diese Filterauswahl gefunden.")
            return RedirectResponse(url=f"/?hinweis={msg}", status_code=303)

        random.shuffle(kandidaten)
        limit = max(1, min(anzahl, len(kandidaten)))
        ausgewaehlt = kandidaten[:limit]

        zeit_limit: int | None = None
        if zeit_min.strip():
            try:
                zm = int(zeit_min.strip())
                if zm > 0:
                    zeit_limit = zm
            except ValueError:
                zeit_limit = None

        quiz_id_virtuell = "wiederholung" if nur_schwach_aktiv else "auswahl"
        titel_teile: list[str] = ["Wiederholung" if nur_schwach_aktiv else "Eigene Klausur"]
        if gesuchte_tags:
            titel_teile.append(", ".join(sorted(gesuchte_tags)[:3]))
        titel_teile.append(f"{len(ausgewaehlt)} Fragen")

        virtuelles_quiz = Quiz(
            quiz_id=quiz_id_virtuell,
            titel=" – ".join(titel_teile),
            fragen=ausgewaehlt,
            zeit_min=zeit_limit,
        )
        sitzung_id = speicher.generiere_sitzung_id(quiz_id_virtuell)
        sitzung = erstelle_sitzung_aus_quiz(
            quiz=virtuelles_quiz,
            sitzung_id=sitzung_id,
            start=aktuelle_zeit_iso(zustand.config.zeitzone),
            modus="klausur",
            app_version=__version__,
        )
        speicher.speichere_sitzung_drive(sitzung, neu=True)
        return RedirectResponse(url=f"/sitzung/{sitzung.sitzung_id}", status_code=303)

    @app.get("/sitzung/{sitzung_id}", response_class=HTMLResponse)
    def sitzung_ansehen(request: Request, sitzung_id: str) -> Any:
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            return RedirectResponse(url="/setup", status_code=303)
        _, bestand, _ = paket
        sitzung = bestand.sitzungen.get(sitzung_id)
        if sitzung is None:
            raise HTTPException(status_code=404, detail=f"Sitzung '{sitzung_id}' nicht gefunden.")

        gemeldet_map = {m.frage_id: m for m in sitzung.gemeldet}

        if sitzung.status == "in_bearbeitung":
            # Klausur-Ansicht (AK-20: keine Musterloesung, kein Feedback!)
            fragen_views: list[dict[str, Any]] = []
            for idx, antwort in enumerate(sitzung.antworten, start=1):
                if antwort.typ == "mc":
                    frage_md, optionen = _bereite_mc_optionen_fuer_anzeige(
                        sitzung.sitzung_id, antwort, bestand, mischen_erlauben=True
                    )
                else:
                    frage_md, optionen = antwort.frage_kopie_md, []

                fragen_views.append(
                    {
                        "nr": idx,
                        "antwort": antwort,
                        "frage_md": frage_md,
                        "optionen": optionen,
                        "ist_mehrfach": antwort.typ == "mc" and len(antwort.richtig) > 1,
                        "gemeldet": gemeldet_map.get(antwort.frage_id),
                    }
                )

            return templates.TemplateResponse(
                request,
                "klausur.html",
                {
                    "aktiv": "klausur",
                    "sitzung": sitzung,
                    "fragen_views": fragen_views,
                    "entwurf_wiederhergestellt": sitzung_id in bestand.entwurf_wiederhergestellt,
                },
            )

        # Abgegebene Sitzung -> Ergebnis- & Bewertungsansicht (read-only, AK-23, FA-35, FA-41)
        bewertung = bestand.bewertungen.get(sitzung_id)
        erreicht, max_punkte, quote = berechne_sitzung_punkte(sitzung, bewertung)
        mc_antworten = [a for a in sitzung.antworten if a.typ == "mc"]
        mc_richtig = sum(1 for a in mc_antworten if a.ergebnis == "richtig")

        antworten_views: list[dict[str, Any]] = []
        for idx, antwort in enumerate(sitzung.antworten, start=1):
            orig_frage = _finde_frage(bestand, antwort.frage_id)
            if antwort.typ == "mc":
                frage_md, optionen = zerlege_mc_frage_kopie(antwort.frage_kopie_md)
            else:
                frage_md, optionen = antwort.frage_kopie_md, []

            eintrag = bewertung.eintraege.get(antwort.antwort_id) if bewertung else None
            ft_badges: list[dict[str, Any]] = []
            if eintrag is not None:
                for ft in eintrag.fehlertypen:
                    kat_eintrag = bestand.katalog.get(ft)
                    ft_badges.append(
                        {
                            "kuerzel": ft,
                            "beschreibung": (
                                kat_eintrag.beschreibung
                                if kat_eintrag is not None
                                else "nicht im Katalog"
                            ),
                            "kategorie": kat_eintrag.kategorie if kat_eintrag else "Unbekannt",
                            "im_katalog": kat_eintrag is not None,
                        }
                    )

            antworten_views.append(
                {
                    "nr": idx,
                    "antwort": antwort,
                    "frage_md": frage_md,
                    "optionen": optionen,
                    "erklaerung_md": orig_frage.erklaerung_md if orig_frage else None,
                    "eintrag": eintrag,
                    "ft_badges": ft_badges,
                    "gemeldet": gemeldet_map.get(antwort.frage_id),
                }
            )

        return templates.TemplateResponse(
            request,
            "ergebnis.html",
            {
                "aktiv": "ergebnis",
                "sitzung": sitzung,
                "bewertung": bewertung,
                "braucht_bewertung": braucht_claude_bewertung(sitzung),
                "erreicht": erreicht,
                "max_punkte": max_punkte,
                "quote": quote,
                "mc_gesamt": len(mc_antworten),
                "mc_richtig": mc_richtig,
                "antworten_views": antworten_views,
                "dateiname": f"sitzungen/{sitzung.sitzung_id}.md",
                "claude_prompt": _claude_bewertung_prompt(sitzung.sitzung_id),
            },
        )

    @app.post("/api/sitzung/{sitzung_id}/entwurf")
    def speichere_entwurf_api(sitzung_id: str, payload: SitzungSpeichernPayload) -> JSONResponse:
        """Schnelles 2s-Autosave in den lokalen Cache (schont Google Drive)."""
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            raise HTTPException(status_code=400, detail="Datenordner nicht konfiguriert.")
        speicher, bestand, _ = paket
        sitzung = bestand.sitzungen.get(sitzung_id)
        if sitzung is None:
            raise HTTPException(status_code=404, detail="Sitzung nicht gefunden.")
        if sitzung.status != "in_bearbeitung":
            raise HTTPException(
                status_code=409,
                detail="Abgegebene Sitzungen können nicht mehr geändert werden.",
            )

        _wende_payload_auf_sitzung_an(sitzung, payload)
        speicher.speichere_entwurf_lokal(sitzung)
        return JSONResponse(
            {
                "ok": True,
                "modus": "lokal",
                "sitzung_id": sitzung.sitzung_id,
                "gespeichert_um": dt.datetime.now().strftime("%H:%M:%S"),
            }
        )

    @app.post("/api/sitzung/{sitzung_id}/speichern")
    def speichere_drive_api(sitzung_id: str, payload: SitzungSpeichernPayload) -> JSONResponse:
        """Atomares Schreiben in sitzungen/ mit externer Konfliktpruefung (NFA-04, AK-25)."""
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            raise HTTPException(status_code=400, detail="Datenordner nicht konfiguriert.")
        speicher, bestand, _ = paket
        sitzung = bestand.sitzungen.get(sitzung_id)
        if sitzung is None:
            raise HTTPException(status_code=404, detail="Sitzung nicht gefunden.")
        if sitzung.status != "in_bearbeitung":
            raise HTTPException(
                status_code=409,
                detail="Abgegebene Sitzungen können nicht mehr geändert werden.",
            )

        _wende_payload_auf_sitzung_an(sitzung, payload)
        ergebnis = speicher.speichere_sitzung_drive(sitzung, neu=False)
        if not ergebnis.konflikt:
            speicher.loesche_entwurf_lokal(sitzung_id)

        return JSONResponse(
            {
                "ok": True,
                "modus": "drive",
                "sitzung_id": ergebnis.sitzung.sitzung_id,
                "konflikt": ergebnis.konflikt,
                "warnung": ergebnis.warnung,
                "gespeichert_um": dt.datetime.now().strftime("%H:%M:%S"),
            }
        )

    @app.post("/api/sitzung/{sitzung_id}/abgeben")
    def sitzung_abgeben_api(sitzung_id: str, payload: SitzungSpeichernPayload) -> JSONResponse:
        """Schliesst eine Klausur ab, wertet MC aus und schreibt atomar in Drive (AK-22, AK-23)."""
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            raise HTTPException(status_code=400, detail="Datenordner nicht konfiguriert.")
        speicher, bestand, _ = paket
        sitzung = bestand.sitzungen.get(sitzung_id)
        if sitzung is None:
            raise HTTPException(status_code=404, detail="Sitzung nicht gefunden.")
        if sitzung.status != "in_bearbeitung":
            raise HTTPException(
                status_code=409,
                detail="Diese Sitzung wurde bereits abgegeben.",
            )

        _wende_payload_auf_sitzung_an(sitzung, payload)
        _werte_mc_aus(sitzung)
        sitzung.status = "abgegeben"
        sitzung.abgabe = aktuelle_zeit_iso(zustand.config.zeitzone)

        ergebnis = speicher.speichere_sitzung_drive(sitzung, neu=False)
        speicher.loesche_entwurf_lokal(sitzung_id)

        ausw = berechne_auswertung(speicher.bestand)
        speicher.schreibe_auswertung_wenn_geaendert(schreibe_auswertung_md(ausw))
        zustand.auswertung = ausw

        return JSONResponse(
            {
                "ok": True,
                "sitzung_id": ergebnis.sitzung.sitzung_id,
                "konflikt": ergebnis.konflikt,
                "warnung": ergebnis.warnung,
                "weiterleitung": f"/sitzung/{ergebnis.sitzung.sitzung_id}",
            }
        )

    @app.get("/auswertung", response_class=HTMLResponse)
    def auswertung_seite(request: Request) -> Any:
        paket = _stelle_speicher_bereit(force=False)
        if paket is None:
            return RedirectResponse(url="/setup", status_code=303)
        _, _, ausw = paket
        return templates.TemplateResponse(
            request,
            "auswertung.html",
            {
                "aktiv": "auswertung",
                "auswertung": ausw,
                "claude_quiz_prompt": _claude_naechstes_quiz_prompt(),
            },
        )

    return app
