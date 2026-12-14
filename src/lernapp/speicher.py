"""In-Memory-Speicher, lokaler Entwurfs-Cache, atomares Schreiben & Konfliktpruefung."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lernapp.config import STANDARD_ZEITZONE, aktuelle_zeit, initialisiere_datenordner, standard_cache_ordner
from lernapp.formate.bewertung import parse_bewertung, pruefe_bewertung
from lernapp.formate.fehlertypen import parse_fehlertypen
from lernapp.formate.gemeinsam import (
    FormatException,
    FormatFehler,
    erkenne_dokumenttyp,
)
from lernapp.formate.modelle import (
    Bewertung,
    FehlertypenKatalog,
    Quiz,
    Sitzung,
)
from lernapp.formate.quiz import parse_quiz, pruefe_quizze_eindeutigkeit
from lernapp.formate.sitzung import parse_sitzung, schreibe_sitzung

DRIVE_KONFLIKT_MUSTER = re.compile(r" \(\d+\)\.md$")


@dataclass
class Bestand:
    """Vollstaendiger In-Memory-Zustand aller geparsten Dateien eines Datenordners."""

    quizze: dict[str, Quiz] = field(default_factory=dict)
    quiz_fehler: list[FormatFehler] = field(default_factory=list)
    sitzungen: dict[str, Sitzung] = field(default_factory=dict)
    sitzung_fehler: list[FormatFehler] = field(default_factory=list)
    bewertungen: dict[str, Bewertung] = field(default_factory=dict)
    bewertung_fehler: list[FormatFehler] = field(default_factory=list)
    katalog: FehlertypenKatalog = field(default_factory=FehlertypenKatalog)
    katalog_fehler: list[FormatFehler] = field(default_factory=list)
    konflikt_dateien: list[Path] = field(default_factory=list)
    entwurf_wiederhergestellt: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SpeicherErgebnis:
    """Rueckgabewert beim Schreiben einer Sitzung in den Drive-Ordner."""

    sitzung: Sitzung
    pfad: Path
    konflikt: bool = False
    warnung: str | None = None


def sha256_bytes(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def atomar_schreiben(pfad: Path, inhalt: str, retries: int = 5) -> str:
    """Schreibt UTF-8/LF atomar ueber eine temporaere Datei im selben Ordner (NFA-04).

    Enthaelt kurze Retries gegen voruebergehende File-Locks (z. B. Google Drive / Windows).
    Gibt den SHA-256-Hash der geschriebenen Bytes zurueck.
    """
    pfad.parent.mkdir(parents=True, exist_ok=True)
    daten = inhalt.replace("\r\n", "\n").encode("utf-8")
    tmp = pfad.with_name(f".{pfad.name}.{os.getpid()}.{time.time_ns()}.tmp")

    try:
        with open(tmp, "wb") as fh:
            fh.write(daten)
            fh.flush()
            os.fsync(fh.fileno())

        letzter_fehler: OSError | None = None
        for versuch in range(retries):
            try:
                os.replace(tmp, pfad)
                return sha256_bytes(daten)
            except OSError as exc:
                letzter_fehler = exc
                if versuch + 1 < retries:
                    time.sleep(0.05 * (versuch + 1))
        assert letzter_fehler is not None
        raise letzter_fehler
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class Speicher:
    """Verwaltet das Einlesen (Variante A In-Memory + mtime/size-Cache) und Schreiben."""

    def __init__(
        self,
        datenordner: Path,
        cache_ordner: Path | None = None,
        zeitzone: str = STANDARD_ZEITZONE,
    ) -> None:
        self.datenordner = datenordner
        self.cache_ordner = cache_ordner or standard_cache_ordner()
        self.entwurf_ordner = self.cache_ordner / "entwuerfe"
        self.zeitzone = zeitzone

        # (pfad -> (mtime_ns, size, sha256, ergebnis_oder_fehler))
        self._datei_cache: dict[Path, tuple[int, int, str, Any]] = {}
        self._bekannte_hashes: dict[Path, str] = {}
        self.bestand: Bestand = Bestand()

    def initialisiere(self) -> None:
        initialisiere_datenordner(self.datenordner)

    def _lese_gecached(self, pfad: Path, parser_fn: Any, force: bool) -> tuple[str, Any]:
        stat = pfad.stat()
        schluessel = (stat.st_mtime_ns, stat.st_size)
        if not force and pfad in self._datei_cache:
            alt_mtime, alt_size, alt_hash, alt_obj = self._datei_cache[pfad]
            if (alt_mtime, alt_size) == schluessel:
                return alt_hash, alt_obj

        roh_bytes = pfad.read_bytes()
        datei_hash = sha256_bytes(roh_bytes)
        text = roh_bytes.decode("utf-8")
        try:
            obj = parser_fn(text, pfad)
        except FormatException as exc:
            obj = exc

        self._datei_cache[pfad] = (stat.st_mtime_ns, stat.st_size, datei_hash, obj)
        return datei_hash, obj

    def _entwurf_pfad(self, sitzung_id: str) -> Path:
        return self.entwurf_ordner / f"{sitzung_id}.md"

    def speichere_entwurf_lokal(self, sitzung: Sitzung) -> Path:
        """Speichert den laufenden Entwurf lokal im Cache-Ordner (ohne Google-Drive-Sync)."""
        pfad = self._entwurf_pfad(sitzung.sitzung_id)
        atomar_schreiben(pfad, schreibe_sitzung(sitzung))
        self.bestand.sitzungen[sitzung.sitzung_id] = sitzung
        return pfad

    def loesche_entwurf_lokal(self, sitzung_id: str) -> None:
        pfad = self._entwurf_pfad(sitzung_id)
        if pfad.exists():
            try:
                pfad.unlink()
            except OSError:
                pass

    def lade_alles(self, force: bool = False) -> Bestand:
        """Liest den gesamten Datenordner inkrementell ein (Variante A aus Abschnitt 15.2)."""
        self.initialisiere()
        if force:
            self._datei_cache.clear()

        bestand = Bestand()
        gesehene_pfade: set[Path] = set()

        # 1. Fehlertypen-Katalog
        katalog_pfad = self.datenordner / "fehlertypen.md"
        if katalog_pfad.is_file():
            gesehene_pfade.add(katalog_pfad)
            _, erg = self._lese_gecached(katalog_pfad, parse_fehlertypen, force)
            if isinstance(erg, FormatException):
                bestand.katalog_fehler.extend(erg.fehler)
            else:
                bestand.katalog = erg

        # 2. Quizze rekursiv einlesen (FA-10 bis FA-12)
        quiz_ordner = self.datenordner / "quizze"
        geparste_quizze: list[Quiz] = []
        if quiz_ordner.is_dir():
            for pfad in sorted(quiz_ordner.rglob("*.md")):
                if not pfad.is_file():
                    continue
                if DRIVE_KONFLIKT_MUSTER.search(pfad.name):
                    bestand.konflikt_dateien.append(pfad)
                    continue
                gesehene_pfade.add(pfad)

                def _parse_quiz_wenn_markiert(text: str, p: Path) -> Quiz | None:
                    if erkenne_dokumenttyp(text) != "quiz":
                        return None
                    return parse_quiz(text, pfad=p)

                _, erg = self._lese_gecached(pfad, _parse_quiz_wenn_markiert, force)
                if isinstance(erg, FormatException):
                    bestand.quiz_fehler.extend(erg.fehler)
                elif erg is not None:
                    geparste_quizze.append(erg)

        # Doppelte quiz_id / frage_id ueber alle Quiz-Dateien pruefen (FA-12, AK-12)
        duplikat_map = pruefe_quizze_eindeutigkeit(geparste_quizze)
        fehlerhafte_quiz_pfade = set(duplikat_map.keys())
        for fehler_liste in duplikat_map.values():
            bestand.quiz_fehler.extend(fehler_liste)

        for quiz in geparste_quizze:
            key: Path | str = quiz.pfad if quiz.pfad is not None else quiz.quiz_id
            if key not in fehlerhafte_quiz_pfade:
                bestand.quizze[quiz.quiz_id] = quiz

        # 3. Sitzungen einlesen
        sitzung_ordner = self.datenordner / "sitzungen"
        geparste_sitzungen: list[Sitzung] = []
        if sitzung_ordner.is_dir():
            for pfad in sorted(sitzung_ordner.glob("*.md")):
                if not pfad.is_file():
                    continue
                if DRIVE_KONFLIKT_MUSTER.search(pfad.name):
                    bestand.konflikt_dateien.append(pfad)
                    continue
                gesehene_pfade.add(pfad)

                def _parse_sitzung_wenn_markiert(text: str, p: Path) -> Sitzung | None:
                    if erkenne_dokumenttyp(text) != "sitzung":
                        return None
                    return parse_sitzung(text, pfad=p)

                datei_hash, erg = self._lese_gecached(pfad, _parse_sitzung_wenn_markiert, force)
                if isinstance(erg, FormatException):
                    bestand.sitzung_fehler.extend(erg.fehler)
                elif erg is not None:
                    self._bekannte_hashes[pfad] = datei_hash
                    # Pruefe ob ein neuerer lokaler Entwurf fuer in_bearbeitung existiert
                    sitzung = erg
                    if sitzung.status == "in_bearbeitung":
                        entwurf = self._entwurf_pfad(sitzung.sitzung_id)
                        if entwurf.is_file():
                            try:
                                if entwurf.stat().st_mtime_ns > pfad.stat().st_mtime_ns:
                                    entwurf_obj = parse_sitzung(
                                        entwurf.read_text(encoding="utf-8"), pfad=pfad
                                    )
                                    if entwurf_obj.status == "in_bearbeitung":
                                        sitzung = entwurf_obj
                                        bestand.entwurf_wiederhergestellt.append(sitzung.sitzung_id)
                            except (OSError, FormatException):
                                pass
                    geparste_sitzungen.append(sitzung)

        # Neueste Sitzungen zuerst sortieren
        geparste_sitzungen.sort(key=lambda s: (s.start, s.sitzung_id), reverse=True)
        for sitzung in geparste_sitzungen:
            bestand.sitzungen[sitzung.sitzung_id] = sitzung

        # 4. Bewertungen einlesen und gegen Sitzung + Katalog pruefen (FA-40, FA-42)
        bewertung_ordner = self.datenordner / "bewertungen"
        if bewertung_ordner.is_dir():
            for pfad in sorted(bewertung_ordner.glob("*.md")):
                if not pfad.is_file():
                    continue
                if DRIVE_KONFLIKT_MUSTER.search(pfad.name):
                    bestand.konflikt_dateien.append(pfad)
                    continue
                gesehene_pfade.add(pfad)

                def _parse_bew_wenn_markiert(text: str, p: Path) -> Bewertung | None:
                    if erkenne_dokumenttyp(text) != "bewertung":
                        return None
                    return parse_bewertung(text, pfad=p)

                _, erg = self._lese_gecached(pfad, _parse_bew_wenn_markiert, force)
                if isinstance(erg, FormatException):
                    bestand.bewertung_fehler.extend(erg.fehler)
                elif erg is not None:
                    passende_sitzung = bestand.sitzungen.get(erg.sitzung_id)
                    geprueft = pruefe_bewertung(
                        erg,
                        sitzung=passende_sitzung,
                        katalog=bestand.katalog if len(bestand.katalog) > 0 else None,
                    )
                    bestand.bewertungen[geprueft.sitzung_id] = geprueft

        # Veraltete Cache-Eintraege geloeschter Dateien entfernen
        for alt_pfad in list(self._datei_cache):
            if alt_pfad not in gesehene_pfade:
                self._datei_cache.pop(alt_pfad, None)

        self.bestand = bestand
        return bestand

    def generiere_sitzung_id(self, quiz_id: str, jetzt: dt.datetime | None = None) -> str:
        """Erzeugt eine kollisionsfreie Sitzungs-ID nach Abschnitt 9.1 Nr. 1."""
        zeitpunkt = jetzt or aktuelle_zeit(self.zeitzone)
        basis = f"{zeitpunkt.strftime('%Y-%m-%d_%H%M')}_{quiz_id}"
        sitzung_ordner = self.datenordner / "sitzungen"
        sitzung_ordner.mkdir(parents=True, exist_ok=True)

        kandidat = basis
        zaehler = 2
        while (sitzung_ordner / f"{kandidat}.md").exists() or kandidat in self.bestand.sitzungen:
            kandidat = f"{basis}-{zaehler}"
            zaehler += 1
        return kandidat

    def _naechste_konflikt_id(self, basis_id: str) -> str:
        sitzung_ordner = self.datenordner / "sitzungen"
        zaehler = 1
        while True:
            kandidat = f"{basis_id}-konflikt-{zaehler}"
            if not (sitzung_ordner / f"{kandidat}.md").exists():
                return kandidat
            zaehler += 1

    def speichere_sitzung_drive(
        self, sitzung: Sitzung, neu: bool = False
    ) -> SpeicherErgebnis:
        """Schreibt eine Sitzung atomar in sitzungen/ inkl. Konfliktpruefung (NFA-04, AK-25)."""
        sitzung_ordner = self.datenordner / "sitzungen"
        sitzung_ordner.mkdir(parents=True, exist_ok=True)
        pfad = sitzung.pfad or (sitzung_ordner / f"{sitzung.sitzung_id}.md")

        konflikt = False
        warnung: str | None = None

        if not neu and pfad.is_file():
            aktueller_hash = sha256_bytes(pfad.read_bytes())
            bekannter_hash = self._bekannte_hashes.get(pfad)
            if bekannter_hash is not None and aktueller_hash != bekannter_hash:
                # Externe Aenderung erkannt! Nicht ueberschreiben (NFA-04, AK-25).
                alte_id = sitzung.sitzung_id
                neue_id = self._naechste_konflikt_id(alte_id)
                sitzung.sitzung_id = neue_id
                for antwort in sitzung.antworten:
                    if antwort.antwort_id.startswith(f"{alte_id}#"):
                        antwort.antwort_id = neue_id + antwort.antwort_id[len(alte_id) :]
                pfad = sitzung_ordner / f"{neue_id}.md"
                konflikt = True
                warnung = (
                    f"Die Sitzungsdatei '{alte_id}.md' wurde extern geändert (z. B. in Obsidian). "
                    f"Sie wurde nicht überschrieben; dein aktueller Stand wurde stattdessen unter "
                    f"'{pfad.name}' gespeichert."
                )

        inhalt = schreibe_sitzung(sitzung)
        neuer_hash = atomar_schreiben(pfad, inhalt)
        sitzung.pfad = pfad
        self._bekannte_hashes[pfad] = neuer_hash

        # Cache-Eintrag direkt aktualisieren, damit nachfolgendes lade_alles konsistent ist
        stat = pfad.stat()
        self._datei_cache[pfad] = (stat.st_mtime_ns, stat.st_size, neuer_hash, sitzung)
        self.bestand.sitzungen[sitzung.sitzung_id] = sitzung

        if sitzung.status == "abgegeben":
            self.loesche_entwurf_lokal(sitzung.sitzung_id)

        return SpeicherErgebnis(
            sitzung=sitzung,
            pfad=pfad,
            konflikt=konflikt,
            warnung=warnung,
        )

    def schreibe_auswertung_wenn_geaendert(self, inhalt: str) -> bool:
        """Schreibt auswertung.md nur bei inhaltlicher Aenderung (FA-51, AK-35)."""
        pfad = self.datenordner / "auswertung.md"
        ziel_bytes = inhalt.replace("\r\n", "\n").encode("utf-8")
        if pfad.is_file():
            try:
                if pfad.read_bytes() == ziel_bytes:
                    return False
            except OSError:
                pass
        atomar_schreiben(pfad, inhalt)
        return True
