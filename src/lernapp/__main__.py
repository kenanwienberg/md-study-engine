"""Kommandozeilen-Einstiegspunkt fuer die Lern-App (lernapp starten / pruefen)."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser
from pathlib import Path

from lernapp import __version__
from lernapp.config import lade_config
from lernapp.formate.bewertung import parse_bewertung, pruefe_bewertung
from lernapp.formate.fehlertypen import parse_fehlertypen
from lernapp.formate.gemeinsam import (
    FormatException,
    erkenne_dokumenttyp,
)
from lernapp.formate.modelle import Bewertung, FehlertypenKatalog, Quiz, Sitzung
from lernapp.formate.quiz import parse_quiz, pruefe_quizze_eindeutigkeit
from lernapp.formate.sitzung import parse_sitzung

BEKANNTE_TYPEN = {"quiz", "sitzung", "bewertung", "fehlertypen"}


def _sammle_md_dateien(pfade: list[Path]) -> tuple[list[tuple[Path, bool]], list[str]]:
    """Sammelt zu pruefende .md-Dateien.

    Gibt Paare (pfad, explizit_angegeben) sowie Fehler fuer nicht existierende Pfade zurueck.
    """
    dateien: list[tuple[Path, bool]] = []
    fehler: list[str] = []
    gesehen: set[Path] = set()

    for pfad in pfade:
        if not pfad.exists():
            fehler.append(f"{pfad}: Datei oder Ordner nicht gefunden.")
            continue
        if pfad.is_file():
            aufgeloest = pfad.resolve()
            if aufgeloest not in gesehen:
                gesehen.add(aufgeloest)
                dateien.append((pfad, True))
        elif pfad.is_dir():
            for kind in sorted(pfad.rglob("*.md")):
                if kind.is_file():
                    aufgeloest = kind.resolve()
                    if aufgeloest not in gesehen:
                        gesehen.add(aufgeloest)
                        dateien.append((kind, False))

    return dateien, fehler


def _suche_geschwister_kontext(
    bewertung_pfad: Path, sitzung_id: str
) -> tuple[Sitzung | None, FehlertypenKatalog | None]:
    """Sucht bei Einzeldatei-Pruefung nach zugehoeriger Sitzung und fehlertypen.md."""
    basis = bewertung_pfad.parent.parent
    sitzung: Sitzung | None = None
    katalog: FehlertypenKatalog | None = None

    sitzung_pfad = basis / "sitzungen" / f"{sitzung_id}.md"
    if sitzung_pfad.is_file():
        try:
            sitzung = parse_sitzung(sitzung_pfad.read_text(encoding="utf-8"), pfad=sitzung_pfad)
        except FormatException:
            sitzung = None

    katalog_pfad = basis / "fehlertypen.md"
    if katalog_pfad.is_file():
        try:
            katalog = parse_fehlertypen(
                katalog_pfad.read_text(encoding="utf-8"), pfad=katalog_pfad
            )
        except FormatException:
            katalog = None

    return sitzung, katalog


def pruefe_pfade(pfade: list[Path]) -> tuple[int, list[str], list[str]]:
    """Prueft Dateien/Ordner und liefert (exit_code, ok_zeilen, fehler_zeilen)."""
    dateien, pfad_fehler = _sammle_md_dateien(pfade)
    ok_zeilen: list[str] = []
    fehler_zeilen: list[str] = list(pfad_fehler)

    geparste_quizze: list[Quiz] = []
    geparste_sitzungen: dict[str, Sitzung] = {}
    geparste_bewertungen: list[tuple[Path, Bewertung]] = []
    katalog: FehlertypenKatalog | None = None

    # 1. Einzeldatei-Pruefung
    for pfad, explizit in dateien:
        try:
            text = pfad.read_text(encoding="utf-8")
        except OSError as exc:
            fehler_zeilen.append(f"{pfad}: Konnte Datei nicht lesen ({exc}).")
            continue

        doktyp = erkenne_dokumenttyp(text)
        if doktyp is None:
            if explizit:
                fehler_zeilen.append(
                    f"{pfad}:1: Kein gueltiges lernapp-Frontmatter ('lernapp: quiz|sitzung|bewertung|fehlertypen') gefunden."
                )
            continue

        if doktyp == "auswertung":
            continue

        if doktyp not in BEKANNTE_TYPEN:
            fehler_zeilen.append(
                f"{pfad}:2: Unbekannter Dokumenttyp 'lernapp: {doktyp}'."
            )
            continue

        try:
            if doktyp == "quiz":
                quiz = parse_quiz(text, pfad=pfad)
                geparste_quizze.append(quiz)
                ok_zeilen.append(
                    f"OK [quiz] {pfad} ({quiz.quiz_id}, {len(quiz.fragen)} Fragen)"
                )
            elif doktyp == "sitzung":
                sitzung = parse_sitzung(text, pfad=pfad)
                geparste_sitzungen[sitzung.sitzung_id] = sitzung
                ok_zeilen.append(
                    f"OK [sitzung] {pfad} ({sitzung.sitzung_id}, {len(sitzung.antworten)} Antworten)"
                )
            elif doktyp == "bewertung":
                bewertung = parse_bewertung(text, pfad=pfad)
                geparste_bewertungen.append((pfad, bewertung))
            elif doktyp == "fehlertypen":
                kat = parse_fehlertypen(text, pfad=pfad)
                katalog = kat
                ok_zeilen.append(f"OK [fehlertypen] {pfad} ({len(kat)} Fehlertypen)")
        except FormatException as exc:
            for f in exc.fehler:
                fehler_zeilen.append(str(f))

    # 2. Dateiuebergreifende Eindeutigkeit fuer Quizze (FA-12, AK-12)
    if len(geparste_quizze) > 1:
        duplikate = pruefe_quizze_eindeutigkeit(geparste_quizze)
        for _, fehler_liste in duplikate.items():
            for f in fehler_liste:
                fehler_zeilen.append(str(f))

    # 3. Bewertungen ggf. gegen Sitzung und Katalog gegenpruefen
    for pfad, bewertung in geparste_bewertungen:
        sitzung = geparste_sitzungen.get(bewertung.sitzung_id)
        kat = katalog
        if sitzung is None or kat is None:
            geschwister_sitzung, geschwister_kat = _suche_geschwister_kontext(
                pfad, bewertung.sitzung_id
            )
            sitzung = sitzung or geschwister_sitzung
            kat = kat or geschwister_kat

        geprueft = pruefe_bewertung(bewertung, sitzung=sitzung, katalog=kat)
        if geprueft.meldungen:
            for m in geprueft.meldungen:
                fehler_zeilen.append(str(m))
        else:
            ok_zeilen.append(
                f"OK [bewertung] {pfad} ({geprueft.sitzung_id}, {len(geprueft.eintraege)} Eintraege)"
            )

    exit_code = 1 if fehler_zeilen else 0
    return exit_code, ok_zeilen, fehler_zeilen


def starte_server(
    port_override: int | None = None,
    oeffne_browser: bool = True,
    config_pfad: Path | None = None,
) -> int:
    """Startet den lokalen Webserver strikt auf 127.0.0.1 (FA-01, FA-02, AK-02)."""
    import uvicorn

    from lernapp.web.app import create_app

    cfg = lade_config(config_pfad)
    port = port_override or cfg.port
    url = f"http://127.0.0.1:{port}"
    app = create_app(config_pfad=config_pfad)

    if oeffne_browser:
        def _browser_oeffnen() -> None:
            time.sleep(0.8)
            webbrowser.open(url)

        threading.Thread(target=_browser_oeffnen, daemon=True).start()

    print(f"Lern-App laeuft lokal unter {url} (Beenden mit Strg+C)", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lernapp",
        description="Lokale Lern-App fuer Markdown-basierte Quizze, Klausuren und Bewertungen.",
    )
    parser.add_argument("--version", action="version", version=f"lernapp {__version__}")
    parser.add_argument("--port", type=int, default=None, help="Port fuer den lokalen Server.")
    parser.add_argument("--config", type=Path, default=None, help="Pfad zu einer alternativen config.toml.")
    parser.add_argument(
        "--kein-browser",
        action="store_true",
        help="Browser beim Start nicht automatisch oeffnen.",
    )

    sub = parser.add_subparsers(dest="befehl")

    p_pruefen = sub.add_parser(
        "pruefen",
        help="Prueft Quiz-, Bewertungs-, Sitzungs- und Fehlertypen-Dateien (Exit-Code 0 = gueltig).",
    )
    p_pruefen.add_argument(
        "pfade",
        nargs="+",
        type=Path,
        help="Eine oder mehrere Markdown-Dateien oder Ordner.",
    )

    p_start = sub.add_parser(
        "starten",
        help="Startet den lokalen Webserver auf 127.0.0.1 und oeffnet den Browser.",
    )
    p_start.add_argument("--port", type=int, default=None, help="Port (Standard: 8765 oder config.toml).")
    p_start.add_argument("--config", type=Path, default=None, help="Pfad zu einer alternativen config.toml.")
    p_start.add_argument(
        "--kein-browser",
        action="store_true",
        help="Browser beim Start nicht automatisch oeffnen.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI-Hauptfunktion."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.befehl == "pruefen":
        exit_code, ok_zeilen, fehler_zeilen = pruefe_pfade(args.pfade)
        for zeile in ok_zeilen:
            print(zeile)
        for zeile in fehler_zeilen:
            print(f"FEHLER: {zeile}", file=sys.stderr)
        if not ok_zeilen and not fehler_zeilen:
            print("Keine lernapp-Dateien gefunden.")
        return exit_code

    return starte_server(
        port_override=args.port,
        oeffne_browser=not args.kein_browser,
        config_pfad=args.config,
    )


if __name__ == "__main__":
    raise SystemExit(main())
