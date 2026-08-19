"""Riconoscimento di cio' che NON va tradotto.

Il traduttore offline sbaglia in modo prevedibile su nomi propri, sigle e
frasi iconiche dei videogiochi: verificato che "Level Up!" diventa "Livello
in su!", "Press Start" diventa "Stampa Avvio" e "Game Over" diventa "Gioco".
Qui si intercettano questi casi prima che arrivino al traduttore.

Due meccanismi:
- salto completo: la stringa viene lasciata identica all'originale;
- protezione: il termine viene sostituito da un segnaposto prima della
  traduzione e ripristinato dopo, cosi' resta intatto anche dentro una frase
  piu' lunga ("Welcome to Night City" -> "Benvenuti a Night City").
"""

import json
import re

# Frasi iconiche dei videogiochi che in italiano si lasciano in inglese.
# Sono anche, empiricamente, quelle su cui il traduttore offline sbaglia di piu'.
DEFAULT_KEEP_TERMS = [
    "Level Up",
    "Game Over",
    "Press Start",
    "Insert Coin",
    "High Score",
    "Checkpoint",
    "Respawn",
    "Headshot",
    "Combo",
    "Fatality",
    "Perfect",
    "K.O.",
    "Fight",
    "Loading",
    "Autosave",
    "Boss",
    "Player",
    "Continue?",
    "New Game",
    "Start",
]

# Segnaposto verificato empiricamente: sopravvive intatto ad Argos Translate,
# a differenza di forme come __T0__ o @@0@@ che vengono alterate.
_SENTINEL = "ZZQ{}ZZ"
_SENTINEL_RE = re.compile(r"ZZQ(\d+)ZZ", re.IGNORECASE)

# Sigle brevi tutte maiuscole (HP, MP, XP, FPS): tradurle non ha senso.
# Il limite di 3 caratteri e' voluto: parole come AMMO devono essere tradotte.
_ACRONYM_RE = re.compile(r"^[A-Z0-9.]{1,3}$")
_HAS_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)


class Glossary:
    def __init__(self, keep_terms=None):
        self.keep_terms = list(keep_terms) if keep_terms is not None else list(DEFAULT_KEEP_TERMS)
        self._rebuild()

    def _rebuild(self):
        """Precompila le espressioni regolari dei termini da preservare,
        dal piu' lungo al piu' corto: cosi' 'New Game' vince su 'Game' e non
        si spezza un termine dentro l'altro."""
        terms = sorted((t for t in self.keep_terms if t.strip()), key=len, reverse=True)
        self._patterns = []
        for term in terms:
            # \b non funziona con termini che finiscono per punteggiatura
            # (es. "K.O." o "Continue?"), quindi il confine si mette solo dove
            # il termine inizia/finisce con un carattere di parola.
            prefix = r"\b" if term[:1].isalnum() else ""
            suffix = r"\b" if term[-1:].isalnum() else ""
            self._patterns.append(
                (term, re.compile(prefix + re.escape(term) + suffix, re.IGNORECASE))
            )

    def set_terms(self, terms):
        self.keep_terms = list(terms)
        self._rebuild()

    def should_skip(self, text):
        """True se la stringa va lasciata com'e', senza passare dal traduttore."""
        stripped = text.strip()
        if not stripped:
            return True
        # Niente lettere: numeri, percentuali, orari, barre di vita "12/50"
        if not _HAS_LETTER_RE.search(stripped):
            return True
        # Carattere singolo
        if len(stripped) == 1:
            return True
        # Sigla breve tutta maiuscola
        if _ACRONYM_RE.match(stripped):
            return True
        # La stringa intera coincide con un termine da preservare.
        # Si prova anche senza la punteggiatura ai bordi, perche' a schermo
        # queste frasi compaiono spesso enfatizzate ("Level Up!", "Game Over.").
        bare = stripped.strip("!?.,:;·*-—–\"'()[]<> ").strip()
        for _term, pattern in self._patterns:
            if pattern.fullmatch(stripped) or (bare and pattern.fullmatch(bare)):
                return True
        return False

    def protect(self, text):
        """Sostituisce i termini da preservare con segnaposto.
        Ritorna (testo_mascherato, mappa_segnaposto)."""
        mapping = {}
        masked = text
        for term, pattern in self._patterns:
            def _replace(match):
                index = len(mapping)
                key = _SENTINEL.format(index)
                mapping[key] = match.group(0)
                return key

            masked = pattern.sub(_replace, masked)
        return masked, mapping

    def restore(self, text, mapping):
        """Rimette i termini originali al posto dei segnaposto. Il confronto
        e' insensibile alle maiuscole perche' il traduttore puo' alterarle."""
        if not mapping:
            return text

        def _replace(match):
            key = _SENTINEL.format(match.group(1))
            for stored_key, value in mapping.items():
                if stored_key.upper() == key.upper():
                    return value
            return match.group(0)

        return _SENTINEL_RE.sub(_replace, text)


def load_terms(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return [str(item) for item in data]
    except (OSError, ValueError):
        pass
    return list(DEFAULT_KEEP_TERMS)


def save_terms(path, terms):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(list(terms), handle, ensure_ascii=False, indent=2)
