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


# --- trip computer units -------------------------------------------------------------------------
# Spritmonitor stores bc_consumption, bc_quantity and bc_speed as given, in the vehicle's trip
# computer unit, so values are converted to it. Consumption is reduced to energy (kWh) or fuel
# (litres) per km, or its inverse, so any two units of the same kind convert.

MILE_KM = 1.609344
_CONSUMPTION_UNITS = {
    # unit: (kind, function giving amount per km)
    "kwh/100km": ("energy", lambda v: v / 100),
    "kwh/100mi": ("energy", lambda v: v / 100 / MILE_KM),
    "wh/km": ("energy", lambda v: v / 1000),
    "wh/mi": ("energy", lambda v: v / 1000 / MILE_KM),
    "km/kwh": ("energy", lambda v: 1 / v),
    "mi/kwh": ("energy", lambda v: 1 / (v * MILE_KM)),
    "l/100km": ("fuel", lambda v: v / 100),
    "km/l": ("fuel", lambda v: 1 / v),
    "mpg (us)": ("fuel", lambda v: 3.785411784 / (v * MILE_KM)),
    "mpg (imp)": ("fuel", lambda v: 4.54609 / (v * MILE_KM)),
    "kg/100km": ("gas", lambda v: v / 100),
    "km/kg": ("gas", lambda v: 1 / v),
    "mi/kg": ("gas", lambda v: 1 / (v * MILE_KM)),
}
_PER_KM_TO_UNIT = {
    "kwh/100km": lambda a: a * 100,
    "kwh/100mi": lambda a: a * 100 * MILE_KM,
    "wh/km": lambda a: a * 1000,
    "wh/mi": lambda a: a * 1000 * MILE_KM,
    "km/kwh": lambda a: 1 / a,
    "mi/kwh": lambda a: 1 / a / MILE_KM,
    "l/100km": lambda a: a * 100,
    "km/l": lambda a: 1 / a,
    "mpg (us)": lambda a: 3.785411784 / a / MILE_KM,
    "mpg (imp)": lambda a: 4.54609 / a / MILE_KM,
    "kg/100km": lambda a: a * 100,
    "km/kg": lambda a: 1 / a,
    "mi/kg": lambda a: 1 / a / MILE_KM,
}
# Consumption units that count distance in miles; the trip computer's average speed is then in mph
_MILE_CONSUMPTION_UNITS = {"mi/kwh", "kwh/100mi", "wh/mi", "mpg (us)", "mpg (imp)", "mi/kg"}
_SPEED_UNITS = {"km/h": 1.0, "kmh": 1.0, "mph": MILE_KM, "mi/h": MILE_KM}
_ENERGY_UNITS = {"wh": 0.001, "kwh": 1.0, "mwh": 1000.0}
NOT_CONVERTIBLE = object()


def _unit(unit) -> str:
    return re.sub(r"\s+", " ", str(unit or "").strip().lower()).replace(" /", "/").replace("/ ", "/")


def convert_consumption(value: float, from_unit, to_unit):
    """A trip computer consumption in the vehicle's unit.

    Without a sensor unit, or without the vehicle's unit, the value is passed on as it is. Units
    that can't be converted (unknown, or electricity against fuel) give NOT_CONVERTIBLE.
    """
    source, target = _unit(from_unit), _unit(to_unit)
    if not source or not target or source == target:
        return value
    if source not in _CONSUMPTION_UNITS or target not in _CONSUMPTION_UNITS:
        return NOT_CONVERTIBLE
    kind, per_km = _CONSUMPTION_UNITS[source]
    if kind != _CONSUMPTION_UNITS[target][0] or value <= 0:
        return NOT_CONVERTIBLE
    return round(_PER_KM_TO_UNIT[target](per_km(value)), 2)


def speed_unit(consumption_unit, distance_unit) -> str | None:
    """The unit Spritmonitor shows a vehicle's trip computer average speed in.

    It follows the distance in the trip computer's consumption unit (mph for mi/kWh or MPG, km/h
    for kWh/100km or l/100km), which can differ from the vehicle's own distance unit. Only
    without a consumption unit does the vehicle's distance unit decide.
    """
    consumption = _unit(consumption_unit)
    if consumption:
        return "mph" if consumption in _MILE_CONSUMPTION_UNITS else "km/h"
    return {"km": "km/h", "mi": "mph"}.get(_unit(distance_unit))


def convert_speed(value: float, from_unit, target):
    """A trip computer average speed in the given unit ("km/h" or "mph")."""
    source = _unit(from_unit)
    if not source or not target:
        return value
    if source not in _SPEED_UNITS:
        return NOT_CONVERTIBLE
    return round(value * _SPEED_UNITS[source] / _SPEED_UNITS[target], 1)


def convert_quantity(value: float, from_unit):
    """A trip computer absolute consumption: energy in kWh, anything else as it is."""
    source = _unit(from_unit)
    if source in _ENERGY_UNITS:
        return round(value * _ENERGY_UNITS[source], 2)
    return value


# --- countries ---------------------------------------------------------------------------------
# Spritmonitor's numeric country ids (API 1.2.1+), by ISO 3166 code, so Home Assistant's country
# picker can show the names in the user's language. The comment is the code fuelings.json returns.
COUNTRY_IDS = {
    "DE": 1,  # D
    "AT": 2,  # A
    "CH": 3,  # CH
    "FR": 4,  # F
    "BE": 5,  # B
    "CA": 6,  # CDN
    "CZ": 7,  # CZ
    "DK": 8,  # DK
    "ES": 9,  # E
    "FI": 10,  # FIN
    "LI": 11,  # FL
    "GB": 12,  # GB
    "GR": 13,  # GR
    "HU": 14,  # H
    "IT": 15,  # I
    "IE": 16,  # IRL
    "IS": 17,  # IS
    "LU": 18,  # L
    "LT": 19,  # LT
    "LV": 20,  # LV
    "MT": 21,  # M
    "MA": 22,  # MA
    "MC": 23,  # MC
    "NO": 24,  # N
    "NL": 25,  # NL
    "PT": 26,  # P
    "PL": 27,  # PL
    "RO": 28,  # RO
    "RU": 29,  # RUS
    "SE": 30,  # S
    "SK": 31,  # SK
    "SI": 32,  # SLO
    "HR": 33,  # HR
    "UA": 34,  # UA
    "AD": 35,  # AND
    "BA": 36,  # BiH
    "RS": 37,  # SRB
    "EE": 38,  # EST
    "BG": 39,  # BG
    "US": 40,  # USA
    "TR": 41,  # TR
    "AR": 42,  # RA
    "AU": 43,  # AUS
}

# The same ids by the letter code Spritmonitor uses (and fuelings.json returns)
SPRITMONITOR_COUNTRY_CODES = {
    "D": 1, "A": 2, "CH": 3, "F": 4, "B": 5, "CDN": 6, "CZ": 7, "DK": 8, "E": 9, "FIN": 10,
    "FL": 11, "GB": 12, "GR": 13, "H": 14, "I": 15, "IRL": 16, "IS": 17, "L": 18, "LT": 19,
    "LV": 20, "M": 21, "MA": 22, "MC": 23, "N": 24, "NL": 25, "P": 26, "PL": 27, "RO": 28,
    "RUS": 29, "S": 30, "SK": 31, "SLO": 32, "HR": 33, "UA": 34, "AND": 35, "BIH": 36,
    "SRB": 37, "EST": 38, "BG": 39, "USA": 40, "TR": 41, "RA": 42, "AUS": 43,
}


def country_id(value) -> int | None:
    """Spritmonitor's numeric country id from an id, Spritmonitor's letter code or an ISO code
    ("12", 12, "GB", "D", "DE"). Spritmonitor ignores letter codes, so they're turned into the id.
    The codes in both tables mean the same country. None if unknown.
    """
    text = str(value).strip()
    if text.isdigit():
        number = int(text)
        return number if 0 <= number <= max(SPRITMONITOR_COUNTRY_CODES.values()) else None
    code = text.upper()
    return SPRITMONITOR_COUNTRY_CODES.get(code, COUNTRY_IDS.get(code))


class UnknownCountry(str):
    """A country value Spritmonitor doesn't know. It's left out of the entry, and reported."""
