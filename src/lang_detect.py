"""Rilevamento automatico della lingua del testo riconosciuto a schermo.

Usa lingua-language-detector, che funziona offline ed e' piu' affidabile
delle alternative sulle stringhe corte tipiche delle interfacce di gioco
("New Game", "Nouvelle partie"...). Il rilevamento va fatto sull'insieme di
tutto il testo visibile, non riga per riga: una singola parola e' spesso
ambigua, il testo intero quasi mai.
"""

from lingua import Language, LanguageDetectorBuilder

# Lingue candidate. Restringere l'insieme migliora accuratezza e memoria
# rispetto a caricarle tutte.
_CANDIDATES = {
    "en": Language.ENGLISH,
    "it": Language.ITALIAN,
    "fr": Language.FRENCH,
    "de": Language.GERMAN,
    "es": Language.SPANISH,
    "pt": Language.PORTUGUESE,
    "nl": Language.DUTCH,
    "pl": Language.POLISH,
    "ru": Language.RUSSIAN,
    "ja": Language.JAPANESE,
    "ko": Language.KOREAN,
    "zh": Language.CHINESE,
    "tr": Language.TURKISH,
    "sv": Language.SWEDISH,
    "da": Language.DANISH,
    "fi": Language.FINNISH,
    "cs": Language.CZECH,
    "el": Language.GREEK,
    "ar": Language.ARABIC,
    "he": Language.HEBREW,
    "hi": Language.HINDI,
    "uk": Language.UKRAINIAN,
    "ro": Language.ROMANIAN,
    "hu": Language.HUNGARIAN,
    "vi": Language.VIETNAMESE,
    "id": Language.INDONESIAN,
}

_CODE_BY_LANGUAGE = {lang: code for code, lang in _CANDIDATES.items()}

_detector = None


def _get_detector():
    global _detector
    if _detector is None:
        _detector = (
            LanguageDetectorBuilder.from_languages(*_CANDIDATES.values())
            .with_preloaded_language_models()
            .build()
        )
    return _detector


def detect_language(text, minimum_length=12):
    """Ritorna il codice ISO della lingua rilevata, o None se il testo e'
    troppo corto o ambiguo per dare una risposta affidabile."""
    cleaned = " ".join(text.split())
    if len(cleaned) < minimum_length:
        return None
    try:
        language = _get_detector().detect_language_of(cleaned)
    except Exception:
        return None
    if language is None:
        return None
    return _CODE_BY_LANGUAGE.get(language)


def detect_from_blocks(blocks, minimum_length=12):
    """Rileva la lingua sull'insieme del testo riconosciuto, molto piu'
    affidabile che sulle singole righe."""
    joined = " ".join(b.get("text", "") for b in blocks)
    return detect_language(joined, minimum_length=minimum_length)
