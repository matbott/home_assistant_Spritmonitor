"""Turning Home Assistant states into Spritmonitor's entry fields (tyres, driving style, roads).

Plain functions with no Home Assistant imports. Users can point a field at any entity, such as
an input_select, a select or a template sensor, so its state is matched loosely ("Winter",
"winter tyres" and "wintertires" all mean winter tyres). Values that don't match are ignored.
"""
from __future__ import annotations

import re

TIRES = ("summertires", "wintertires", "allyeartires")
DRIVING_STYLES = ("slow", "normal", "fast")
STREETS = ("autobahn", "city", "land")
EXTRAS = ("ac", "heating", "trailer")

_TIRE_WORDS = (
    ("allyeartires", ("allyear", "all_year", "all year", "all-year", "all season", "all-season",
                      "all_season", "allseason", "ganzjahr", "todo el año", "4 estaciones", "całoroczne",
                      "wielosezonowe", "todo o ano", "quatro estações")),
    ("wintertires", ("winter", "invierno", "zimow", "inverno")),
    ("summertires", ("summer", "sommer", "verano", "letni", "verão", "verao")),
)
_STYLE_WORDS = (
    ("slow", ("slow", "eco", "economic", "gentle", "langsam", "sparsam", "lento", "ekonom", "wolno")),
    ("fast", ("fast", "sport", "dynamic", "schnell", "rápido", "rapido", "szybk")),
    ("normal", ("normal", "comfort", "standard", "normalny")),
)
_STREET_WORDS = {
    "autobahn": ("autobahn", "motorway", "highway", "freeway", "interstate", "autopista", "autovía",
                 "autostrada", "autoestrada"),
    "city": ("city", "town", "urban", "stadt", "ciudad", "miasto", "cidade"),
    "land": ("land", "country", "rural", "countryside", "landstraße", "landstrasse", "carretera",
             "campo", "pozamiejsk", "estrada nacional"),
}
OFF_STATES = {"", "off", "false", "0", "no", "none", "idle", "unavailable", "unknown", "closed", "not_home"}


def _text(value) -> str:
    return str(value).strip().lower() if value is not None else ""


def map_tires(value) -> str | None:
    """summertires / wintertires / allyeartires from a state like "Winter" or "all season"."""
    text = _text(value)
    if text in TIRES:
        return text
    for result, words in _TIRE_WORDS:
        if any(word in text for word in words):
            return result
    return None


def map_driving_style(value) -> str | None:
    """slow / normal / fast from a state like "Eco" or "Sport"."""
    text = _text(value)
    if text in DRIVING_STYLES:
        return text
    for result, words in _STYLE_WORDS:
        if any(word in text for word in words):
            return result
    return None


def map_streets(value) -> list[str]:
    """Road types from a list or a state like "motorway, city", in Spritmonitor's order."""
    if isinstance(value, (list, tuple, set)):
        parts = [_text(part) for part in value]
    else:
        parts = [part.strip() for part in re.split(r"[,;/|+]|\band\b", _text(value))]
    found = set()
    for part in parts:
        if part in STREETS:
            found.add(part)
            continue
        for street, words in _STREET_WORDS.items():
            if any(word in part for word in words):
                found.add(street)
    return [street for street in STREETS if street in found]


def is_on(value) -> bool:
    """Whether an entity counts as "in use": on, heating, cooling and so on, but not off or idle."""
    return _text(value) not in OFF_STATES
