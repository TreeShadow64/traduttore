"""Impostazioni salvate tra un avvio e l'altro."""

import json
import os

from glossary import DEFAULT_KEEP_TERMS

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".traduttore_overlay.json")

DEFAULTS = {
    "source_lang": "auto",
    "target_lang": "it",
    "region": None,
    "interval_ms": 1200,
    "continuous": False,
    "keep_terms": list(DEFAULT_KEEP_TERMS),
}


def load():
    data = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            stored = json.load(handle)
        if isinstance(stored, dict):
            data.update({k: v for k, v in stored.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return data


def save(data):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            json.dump({k: data.get(k) for k in DEFAULTS}, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass
