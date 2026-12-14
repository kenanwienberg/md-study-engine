"""Parser und Writer fuer die Markdown-Formate der Lern-App."""

from lernapp.formate.bewertung import parse_bewertung, pruefe_bewertung
from lernapp.formate.fehlertypen import (
    STARTKATALOG_MD,
    parse_fehlertypen,
    schreibe_startkatalog,
)
from lernapp.formate.gemeinsam import (
    FormatFehler,
    erkenne_dokumenttyp,
    normalisiere_text,
)
from lernapp.formate.modelle import (
    Antwort,
    Bewertung,
    BewertungsEintrag,
    Empfehlung,
    Fehlertyp,
    FehlertypenKatalog,
    Frage,
    FragenKorrektur,
    GemeldeteFrage,
    Meldung,
    NeuerFehlertypVorschlag,
    Option,
    Quiz,
    Sitzung,
)
from lernapp.formate.quiz import parse_quiz, pruefe_quizze_eindeutigkeit
from lernapp.formate.sitzung import (
    erstelle_sitzung_aus_quiz,
    formatiere_mc_frage_kopie,
    parse_sitzung,
    schreibe_sitzung,
)

__all__ = [
    "Antwort",
    "Bewertung",
    "BewertungsEintrag",
    "Empfehlung",
    "Fehlertyp",
    "FehlertypenKatalog",
    "FormatFehler",
    "Frage",
    "FragenKorrektur",
    "GemeldeteFrage",
    "Meldung",
    "NeuerFehlertypVorschlag",
    "Option",
    "Quiz",
    "STARTKATALOG_MD",
    "Sitzung",
    "erkenne_dokumenttyp",
    "erstelle_sitzung_aus_quiz",
    "formatiere_mc_frage_kopie",
    "normalisiere_text",
    "parse_bewertung",
    "parse_fehlertypen",
    "parse_quiz",
    "parse_sitzung",
    "pruefe_bewertung",
    "pruefe_quizze_eindeutigkeit",
    "schreibe_sitzung",
    "schreibe_startkatalog",
]
