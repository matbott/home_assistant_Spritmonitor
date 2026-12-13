"""Repair issues for problems the user would otherwise only find in the log.

Each vehicle gets at most one issue of each kind, updated rather than repeated, and it goes away
by itself once the problem is gone:

- add_fueling_failed: the add_fueling action couldn't store an entry (Spritmonitor rejected it,
  couldn't be reached, or a value it needs couldn't be worked out). In an automation the error
  only reaches the log and the trace, so without this the refuel or charge is lost unnoticed.
  Cleared by the vehicle's next stored entry. A refused token isn't reported here: the
  re-authentication prompt already says so.
- value_left_out: an entry was stored, but one value Spritmonitor can't take was left out (an
  unknown country, a trip computer figure in a unit that can't be converted). One issue per field,
  cleared once an entry goes through without that problem.
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

ISSUE_ADD_FUELING_FAILED = "add_fueling_failed"
ISSUE_VALUE_LEFT_OUT = "value_left_out"
# Fields a value_left_out issue can be about
LEFT_OUT_FIELDS = ("country", "bc_consumption", "bc_quantity", "bc_speed")


def _create(hass: HomeAssistant, issue_id: str, key: str, entry, **placeholders) -> None:
    ir.async_create_issue(
        hass, DOMAIN, issue_id,
        is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key=key,
        translation_placeholders={"name": entry.title, **placeholders},
    )


def report_add_fueling_failed(hass: HomeAssistant, entry, reason: str) -> None:
    _create(hass, f"{ISSUE_ADD_FUELING_FAILED}_{entry.entry_id}", ISSUE_ADD_FUELING_FAILED, entry, reason=reason)


def clear_add_fueling_failed(hass: HomeAssistant, entry) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_ADD_FUELING_FAILED}_{entry.entry_id}")


def report_value_left_out(hass: HomeAssistant, entry, field: str, value: str) -> None:
    _create(hass, f"{ISSUE_VALUE_LEFT_OUT}_{entry.entry_id}_{field}", ISSUE_VALUE_LEFT_OUT, entry,
            field=field, value=value)


def clear_value_left_out(hass: HomeAssistant, entry, field: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_VALUE_LEFT_OUT}_{entry.entry_id}_{field}")


def clear_all(hass: HomeAssistant, entry_id: str) -> None:
    """Forget a removed vehicle's issues."""
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_ADD_FUELING_FAILED}_{entry_id}")
    for field in LEFT_OUT_FIELDS:
        ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_VALUE_LEFT_OUT}_{entry_id}_{field}")
