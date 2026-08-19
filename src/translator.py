"""Traduzione offline del testo riconosciuto, tramite Argos Translate."""

import argostranslate.package as package
import argostranslate.translate as translate

from glossary import Glossary


def list_language_pairs():
    """Ritorna l'elenco delle coppie (from_code, to_code) disponibili
    nell'indice pacchetti di Argos Translate (scaricato al primo utilizzo)."""
    try:
        available = package.get_available_packages()
    except Exception:
        return []
    return sorted({(p.from_code, p.to_code) for p in available if p.from_code != p.to_code})


def list_source_languages():
    return sorted({f for f, _ in list_language_pairs()})


def list_target_languages(from_code="en"):
    """Lingue di destinazione disponibili traducendo da from_code."""
    return sorted({t for f, t in list_language_pairs() if f == from_code})


def is_pair_available(from_code, to_code):
    if from_code == to_code:
        return False
    return (from_code, to_code) in set(list_language_pairs())


def is_pair_installed(from_code, to_code):
    try:
        installed = package.get_installed_packages()
    except Exception:
        return False
    return any(p.from_code == from_code and p.to_code == to_code for p in installed)


class Translator:
    def __init__(self, from_code="en", to_code="it", glossary=None, progress=None):
        """progress: callback opzionale per segnalare il download di un
        pacchetto lingua, che al primo utilizzo puo' richiedere parecchi
        secondi (la GUI la usa per non sembrare bloccata)."""
        self.from_code = from_code
        self.to_code = to_code
        self.glossary = glossary if glossary is not None else Glossary()
        self._progress = progress
        self._cache = {}
        self._ensure_package_installed()

    def _notify(self, message):
        if self._progress is not None:
            self._progress(message)

    def _ensure_package_installed(self):
        if is_pair_installed(self.from_code, self.to_code):
            return
        self._notify(f"Scarico il pacchetto {self.from_code} -> {self.to_code}...")
        ok = package.install_package_for_language_pair(self.from_code, self.to_code)
        if not ok:
            raise RuntimeError(
                f"Nessun pacchetto di traduzione disponibile per {self.from_code} -> {self.to_code}"
            )

    def translate(self, text):
        if not text.strip():
            return ""

        # Nomi propri, sigle, numeri e frasi iconiche: restano come sono.
        if self.glossary.should_skip(text):
            return text

        cached = self._cache.get(text)
        if cached is not None:
            return cached

        # I termini da preservare vengono mascherati con segnaposto, cosi'
        # sopravvivono intatti anche dentro una frase piu' lunga.
        masked, mapping = self.glossary.protect(text)
        try:
            translated = translate.translate(masked, self.from_code, self.to_code)
        except Exception:
            return text
        result = self.glossary.restore(translated, mapping)

        # La cache evita di ritradurre lo stesso testo a ogni fotogramma:
        # nei giochi buona parte dell'interfaccia resta identica.
        if len(self._cache) > 2000:
            self._cache.clear()
        self._cache[text] = result
        return result
