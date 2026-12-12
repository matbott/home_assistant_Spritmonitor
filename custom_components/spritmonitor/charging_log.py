"""The charging log: watches a car's sensors and logs each charge to Spritmonitor.

Opt-in per vehicle in the integration's options. The charge detection itself lives in
charging.py; this module connects it to Home Assistant:

- feeds it the states of the entities the user picked,
- keeps the open charge and unsent charges in a Store, so a restart loses nothing,
- sends each finished charge once, with a clientid, and retries until Spritmonitor confirms it
  with an id. A confirmed charge is never sent again, so a charge the user deletes in
  Spritmonitor stays deleted.
- In "log only" mode nothing is sent: each charge is shown with what would have been sent.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging

import aiohttp

from homeassistant.const import STATE_ON, STATE_OFF, UnitOfEnergy, UnitOfLength
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import DistanceConverter, EnergyConverter

from .charging import ChargeTracker, ClosedCharge
from .const import (
    API_FUELSORTS_URL,
    API_TANK_FUELINGS_URL_TPL,
    AUTH_ERROR_STATUSES,
    CHARGING_LOG_OFF,
    CHARGING_LOG_SEND,
    CONF_BATTERY_LEVEL,
    CONF_CHARGING_LOG,
    CONF_ENERGY_METER,
    CONF_MIN_KWH,
    CONF_ODOMETER,
    CONF_PLUG,
    CONF_VEHICLE_ENERGY,
    CONF_VEHICLE_ID,
    CONF_VEHICLE_TYPE,
    DEFAULT_ELECTRICITY_FUELSORT_ID,
    DEFAULT_MIN_KWH,
    DOMAIN,
    EVENT_CHARGE_LOGGED,
    QUANTITY_UNIT_KWH,
    TANK_TYPE_ELECTRICITY,
    VEHICLE_TYPE_ELECTRIC,
)
from .services import _describe_rejection, api_headers, async_post_fueling
from .tanks import resolve_tank_ids

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
# Minutes to wait before each retry of a send that failed; the last one repeats
RETRY_DELAYS_MINUTES = (5, 15, 60)
# Failed attempts in a row after which a repair issue tells the user
FAILURES_BEFORE_ISSUE = 3

# Entity keys, in the order their states are read at start-up. The odometer comes first, so
# energy metered while the car was also driving (e.g. Home Assistant was offline) isn't counted.
ENTITY_KEYS = (CONF_ODOMETER, CONF_PLUG, CONF_BATTERY_LEVEL, CONF_VEHICLE_ENERGY, CONF_ENERGY_METER)

RESULT_SENT = "sent"
RESULT_LOGGED_ONLY = "logged_only"
RESULT_SKIPPED = "skipped"
RESULT_REJECTED = "rejected"

STATUS_IDLE = "idle"
STATUS_CHARGE_OPEN = "charge_open"
STATUS_RETRYING = "retrying"
STATUSES = [STATUS_IDLE, STATUS_CHARGE_OPEN, STATUS_RETRYING]

ISSUE_FAILING = "charging_log_failing"
ISSUE_REJECTED = "charging_log_rejected"
ISSUE_UNSENT = "charging_log_unsent"
# Finished charges kept on the sensor (newest first), so a skipped one doesn't hide the others
RECENT_CHARGES = 10


def signal_update(entry_id: str) -> str:
    """Dispatcher signal sent whenever the charging log's status changes."""
    return f"{DOMAIN}_charging_log_{entry_id}"


def _float(state) -> float | None:
    if state is None:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def _energy_kwh(state) -> float | None:
    value = _float(state)
    if value is None:
        return None
    unit = state.attributes.get("unit_of_measurement")
    if unit and unit != UnitOfEnergy.KILO_WATT_HOUR and unit in EnergyConverter.VALID_UNITS:
        return EnergyConverter.convert(value, unit, UnitOfEnergy.KILO_WATT_HOUR)
    return value


def _plugged(state) -> bool | None:
    if state is None or state.state not in (STATE_ON, STATE_OFF):
        return None
    return state.state == STATE_ON


class ChargingLog:
    """The charging log of one vehicle (config entry)."""

    def __init__(self, hass: HomeAssistant, entry, coordinator) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        options = entry.options
        self.mode = options.get(CONF_CHARGING_LOG, CHARGING_LOG_OFF)
        self.entities = {key: options.get(key) for key in ENTITY_KEYS if options.get(key)}
        self.min_kwh = float(options.get(CONF_MIN_KWH, DEFAULT_MIN_KWH))
        self.tracker: ChargeTracker | None = None
        self.pending: list[dict] = []
        self.recent: list[dict] = []
        self.failures = 0
        self._store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.charging_log.{entry.entry_id}")
        self._lock = asyncio.Lock()
        self._unsub: list[CALLBACK_TYPE] = []
        self._cancel_retry: CALLBACK_TYPE | None = None
        self._odometer_unit: str | None = None
        # Set when Spritmonitor refuses the token: nothing is sent until re-authentication
        # reloads the vehicle, so a bad token doesn't mean one refused request per charge
        self._token_refused = False
        # Until the odometer has been read, other readings wait, so they can't be counted
        # against an out-of-date position (e.g. the car integration starts after this one).
        self._held: list[tuple[str, object, datetime]] | None = []

    # --- life cycle -------------------------------------------------------------------------

    @staticmethod
    async def async_remove_store(hass: HomeAssistant, entry_id: str) -> None:
        """Forget the stored state and any repair issues when the vehicle is removed."""
        await Store(hass, STORAGE_VERSION, f"{DOMAIN}.charging_log.{entry_id}").async_remove()
        for issue in (ISSUE_FAILING, ISSUE_REJECTED, ISSUE_UNSENT):
            ir.async_delete_issue(hass, DOMAIN, f"{issue}_{entry_id}")

    @staticmethod
    async def async_turned_off(hass: HomeAssistant, entry) -> None:
        """The log is off: keep unsent charges (and say so), but start detection afresh later."""
        store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.charging_log.{entry.entry_id}")
        stored = await store.async_load()
        if not stored:
            return
        if stored.get("tracker"):
            # Charges while the log is off are not logged once it's back on
            stored["tracker"] = None
            await store.async_save(stored)
        _report_unsent(hass, entry, stored.get("pending") or [], sending=False)

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        same_setup = stored.get("entities") == self.entities
        self.tracker = ChargeTracker.from_dict(
            stored.get("tracker") if same_setup else None,
            seed=self.entry.entry_id,
            min_kwh=self.min_kwh,
            has_plug=CONF_PLUG in self.entities,
        )
        self.recent = stored.get("recent", [])
        self.failures = stored.get("failures", 0)
        # Unsent charges are never dropped: outside "send" they wait, with a repair issue
        self.pending = stored.get("pending", [])
        _report_unsent(self.hass, self.entry, self.pending, sending=self.mode == CHARGING_LOG_SEND)

        now = dt_util.utcnow()
        for key in ENTITY_KEYS:
            if key in self.entities:
                self._feed(key, self.hass.states.get(self.entities[key]), now)

        if self.entities:
            self._unsub.append(
                async_track_state_change_event(self.hass, list(self.entities.values()), self._handle_event)
            )
        self._save()
        if self.pending and self.mode == CHARGING_LOG_SEND:
            self.entry.async_create_background_task(
                self.hass, self.async_send_pending(), f"{DOMAIN} charging log send"
            )

    async def async_stop(self) -> None:
        for unsub in self._unsub:
            unsub()
        self._unsub.clear()
        if self._cancel_retry:
            self._cancel_retry()
            self._cancel_retry = None
        await self._store.async_save(self._data())

    # --- status for the sensor ---------------------------------------------------------------

    @property
    def last_charge(self) -> dict | None:
        return self.recent[0] if self.recent else None

    @property
    def status(self) -> str:
        if self.pending and self.mode == CHARGING_LOG_SEND:
            return STATUS_RETRYING
        if self.tracker and self.tracker.open:
            return STATUS_CHARGE_OPEN
        return STATUS_IDLE

    @property
    def attributes(self) -> dict:
        charge = self.tracker.open if self.tracker else None
        return {
            "mode": self.mode,
            "open_charge": {
                "started": charge.start.isoformat(),
                "energy_kwh": charge.energy_kwh,
                "odometer": charge.odometer,
                "battery_level": charge.battery_end,
            } if charge else None,
            "unsent_charges": len(self.pending),
            "last_charge": self.last_charge,
            "recent_charges": self.recent,
        }

    # --- readings ---------------------------------------------------------------------------

    @callback
    def _handle_event(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        new_state = event.data["new_state"]
        # When the reading was taken, so the charging power works out right even if events queue up
        now = new_state.last_updated if new_state is not None else dt_util.utcnow()
        for key, configured in self.entities.items():
            if configured == entity_id:
                self._feed(key, new_state, now)
        self._save()
        self._notify()

    @callback
    def _feed(self, key: str, state, now: datetime) -> None:
        if key == CONF_ODOMETER:
            value = _float(state)
            if value is None:
                return
            self._odometer_unit = state.attributes.get("unit_of_measurement")
            self._handle_closed(self.tracker.update_odometer(value, now))
            if self._held is not None and self.tracker.odometer is not None:
                held, self._held = self._held, None
                for held_key, held_value, held_time in held:
                    self._apply(held_key, held_value, held_time)
            return

        if key == CONF_PLUG:
            value = _plugged(state)
        elif key in (CONF_ENERGY_METER, CONF_VEHICLE_ENERGY):
            value = _energy_kwh(state)
        else:
            value = _float(state)
        if self._held is not None:
            self._held.append((key, value, now))
            del self._held[:-200]
            return
        self._apply(key, value, now)

    @callback
    def _apply(self, key: str, value, now: datetime) -> None:
        update = {
            CONF_PLUG: self.tracker.update_plug,
            CONF_BATTERY_LEVEL: self.tracker.update_battery,
            CONF_VEHICLE_ENERGY: self.tracker.update_vehicle_energy,
            CONF_ENERGY_METER: self.tracker.update_meter,
        }[key]
        self._handle_closed(update(value, now))

    # --- finished charges ---------------------------------------------------------------------

    @callback
    def _handle_closed(self, charges: list[ClosedCharge]) -> None:
        for charge in charges:
            record = self._record(charge)
            if charge.skip_reason:
                _LOGGER.info("Charge of %s not logged: %s", self.entry.title, charge.skip_reason)
                record.update(result=RESULT_SKIPPED, reason=charge.skip_reason)
                self._finish(record)
            elif self.mode == CHARGING_LOG_SEND:
                self.pending.append({"charge": record, "attempts": 0})
                self.entry.async_create_background_task(
                    self.hass, self.async_send_pending(), f"{DOMAIN} charging log send"
                )
            else:
                self.entry.async_create_background_task(
                    self.hass, self._async_log_only(record), f"{DOMAIN} charging log preview"
                )
        if charges:
            self._save()
            self._notify()

    def _record(self, charge: ClosedCharge) -> dict:
        return {
            "clientid": charge.clientid,
            "started": charge.start.isoformat(),
            "ended": charge.end.isoformat(),
            "date": dt_util.as_local(charge.end).strftime("%d.%m.%Y"),
            "energy_kwh": round(charge.energy_kwh, 2) if charge.energy_kwh is not None else None,
            "source": charge.source,
            "odometer": charge.odometer,
            "odometer_unit": self._odometer_unit,
            "battery_level": charge.battery_end,
            "full": charge.is_full,
        }

    async def _async_log_only(self, record: dict) -> None:
        try:
            tank_id, params = await self._async_build(record)
            record.update(result=RESULT_LOGGED_ONLY, tank_id=tank_id, would_send=params)
        except Exception as err:  # noqa: BLE001 - only a preview, never fatal
            record.update(result=RESULT_LOGGED_ONLY, reason=f"preview incomplete: {err}")
        _LOGGER.info("Charge of %s logged only (not sent): %s", self.entry.title, record)
        self._finish(record)

    @callback
    def _finish(self, record: dict) -> None:
        self.recent.insert(0, record)
        del self.recent[RECENT_CHARGES:]
        self.hass.bus.async_fire(
            EVENT_CHARGE_LOGGED,
            {"entry_id": self.entry.entry_id, "vehicle_id": self.entry.data[CONF_VEHICLE_ID], **record},
        )
        self._save()
        self._notify()

    # --- sending ------------------------------------------------------------------------------

    async def async_send_pending(self) -> None:
        """Send unsent charges, oldest first, until one fails."""
        async with self._lock:
            if self._token_refused:
                self._notify()
                return
            if self._cancel_retry:
                self._cancel_retry()
                self._cancel_retry = None
            while self.pending:
                item = self.pending[0]
                outcome = await self._async_send(item)
                if outcome == "retry":
                    item["attempts"] = item.get("attempts", 0) + 1
                    self._schedule_retry(item["attempts"])
                    break
                if outcome == "auth":
                    # The re-authentication flow reloads the vehicle, which sends again
                    self._token_refused = True
                    break
                self.pending.pop(0)
            self._save()
            self._notify()

    async def _async_send(self, item: dict) -> str:
        record = dict(item["charge"])
        vehicle_id = self.entry.data[CONF_VEHICLE_ID]
        try:
            tank_id, params = await self._async_build(record)
            status, reply, text = await async_post_fueling(self.hass, self.entry, vehicle_id, tank_id, params)
        except _AuthError:
            status = AUTH_ERROR_STATUSES[0]
        except (aiohttp.ClientError, TimeoutError, _BuildError) as err:
            return self._failed(str(err) or type(err).__name__)

        if status in AUTH_ERROR_STATUSES:
            _LOGGER.warning("Spritmonitor refused the token while sending a charge of %s", self.entry.title)
            self.entry.async_start_reauth(self.hass)
            return "auth"
        if status != 200:
            return self._failed(f"HTTP {status}: {reply.get('message') or text[:200]}")
        if reply.get("errors"):
            reason = _describe_rejection(reply)
            _LOGGER.error("Spritmonitor rejected a charge of %s: %s", self.entry.title, reason)
            record.update(result=RESULT_REJECTED, reason=reason, sent=params)
            self._create_issue(ISSUE_REJECTED, date=record["date"], reason=reason)
            self.failures = 0
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(ISSUE_FAILING))
            self._finish(record)
            return "done"

        record.update(result=RESULT_SENT, spritmonitor_id=reply.get("id"), tank_id=tank_id, sent=params)
        _LOGGER.info("Charge of %s stored in Spritmonitor as entry %s", self.entry.title, reply.get("id"))
        self.failures = 0
        for issue in (ISSUE_FAILING, ISSUE_REJECTED):
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(issue))
        self._finish(record)
        await self.coordinator.async_request_refresh()
        return "done"

    def _failed(self, reason: str) -> str:
        self.failures += 1
        _LOGGER.warning("Could not send a charge of %s to Spritmonitor (%s), will retry", self.entry.title, reason)
        if self.failures >= FAILURES_BEFORE_ISSUE:
            self._create_issue(ISSUE_FAILING, reason=reason)
        return "retry"

    def _schedule_retry(self, attempts: int) -> None:
        delay = RETRY_DELAYS_MINUTES[min(attempts, len(RETRY_DELAYS_MINUTES)) - 1]

        @callback
        def _retry(_now) -> None:
            self._cancel_retry = None
            self.entry.async_create_background_task(
                self.hass, self.async_send_pending(), f"{DOMAIN} charging log retry"
            )

        self._cancel_retry = async_call_later(self.hass, timedelta(minutes=delay), _retry)

    # --- what is sent ---------------------------------------------------------------------------

    async def _async_build(self, record: dict) -> tuple[int, dict]:
        """The tank and the parameters for Spritmonitor's "add fueling" for a charge."""
        tank_id = await self._async_electric_tank_id()
        previous = await self._async_tank_fuelings(tank_id)
        odometer = self._to_vehicle_unit(record["odometer"], record.get("odometer_unit"))
        if odometer is None:
            raise _BuildError("no odometer reading")
        odometer = round(odometer)

        earlier = [f for f in previous if _as_float(f.get("odometer")) is not None
                   and _as_float(f.get("odometer")) < odometer - 0.5]
        if not previous:
            fueling_type, trip = "first", 0
        else:
            last = max((_as_float(f["odometer"]) for f in earlier), default=None)
            trip = round(odometer - last, 1) if last is not None else 0
            fueling_type = "full" if record["full"] else "notfull"

        params = {
            "date": record["date"],
            "odometer": odometer,
            "trip": trip,
            "quantity": record["energy_kwh"],
            "type": fueling_type,
            "fuelsortid": await self._async_fuelsort_id(previous),
            "quantityunitid": QUANTITY_UNIT_KWH,
            "charge_info": f"source_{record['source']}",
            "clientid": record["clientid"],
        }
        if record["full"]:
            # Spritmonitor stores a full entry with a level below 100 % as partial
            params["percent"] = 100
        elif record.get("battery_level") is not None:
            params["percent"] = round(record["battery_level"])
        return tank_id, params

    def _to_vehicle_unit(self, value: float | None, unit: str | None) -> float | None:
        if value is None:
            return None
        units = (self.coordinator.data or {}).get("units") or {}
        target = {"km": UnitOfLength.KILOMETERS, "mi": UnitOfLength.MILES}.get(units.get("trip"))
        if unit and target and unit != target and unit in DistanceConverter.VALID_UNITS:
            return DistanceConverter.convert(value, unit, target)
        return value

    async def _async_electric_tank_id(self) -> int:
        data = self.coordinator.data or {}
        tank_ids = data.get("tank_ids") or {}
        if data.get("tanks"):
            tank_id = tank_ids.get("electric")
        elif self.entry.data.get(CONF_VEHICLE_TYPE) == VEHICLE_TYPE_ELECTRIC:
            # Without tanks.json an EV's only tank is its main tank
            tank_id = _as_int((data.get("vehicle") or {}).get("maintank")) or 1
        else:
            tank_id = resolve_tank_ids(None, None)["electric"]
        if tank_id is None:
            raise _BuildError("this vehicle has no electricity tank in Spritmonitor")
        return tank_id

    async def _async_get(self, url: str):
        session = async_get_clientsession(self.hass)
        async with session.get(url, headers=api_headers(self.entry), timeout=aiohttp.ClientTimeout(total=30)) as response:
            if response.status in AUTH_ERROR_STATUSES:
                raise _AuthError(f"HTTP {response.status} reading from Spritmonitor")
            if response.status != 200:
                raise _BuildError(f"HTTP {response.status} reading from Spritmonitor")
            return await response.json()

    async def _async_tank_fuelings(self, tank_id: int) -> list[dict]:
        """The latest entries on the tank, to work out the trip since the previous one."""
        url = API_TANK_FUELINGS_URL_TPL.format(vehicle_id=self.entry.data[CONF_VEHICLE_ID], tank_id=tank_id)
        result = await self._async_get(f"{url}?limit=10")
        return [f for f in result if isinstance(f, dict)] if isinstance(result, list) else []

    async def _async_fuelsort_id(self, previous: list[dict]) -> int:
        for fueling in previous:
            if (fuelsort := _as_int(fueling.get("fuelsortid"))) is not None:
                return fuelsort
        try:
            sorts = await self._async_get(API_FUELSORTS_URL)
            for sort in sorts if isinstance(sorts, list) else []:
                if isinstance(sort, dict) and _as_int(sort.get("type")) == TANK_TYPE_ELECTRICITY:
                    return _as_int(sort.get("id")) or DEFAULT_ELECTRICITY_FUELSORT_ID
        except (aiohttp.ClientError, TimeoutError, _BuildError) as err:
            _LOGGER.debug("Could not fetch fuel sorts: %s", err)
        return DEFAULT_ELECTRICITY_FUELSORT_ID

    # --- helpers --------------------------------------------------------------------------------

    def _issue_id(self, issue: str) -> str:
        return f"{issue}_{self.entry.entry_id}"

    def _create_issue(self, issue: str, **placeholders) -> None:
        _create_issue(self.hass, self.entry, issue, **placeholders)

    def _data(self) -> dict:
        return {
            "entities": self.entities,
            "tracker": self.tracker.to_dict() if self.tracker else None,
            "pending": self.pending,
            "recent": self.recent,
            "failures": self.failures,
        }

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(self._data, 5)

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))


def _create_issue(hass: HomeAssistant, entry, issue: str, **placeholders) -> None:
    ir.async_create_issue(
        hass, DOMAIN, f"{issue}_{entry.entry_id}",
        is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key=issue,
        translation_placeholders={"name": entry.title, **placeholders},
    )


def _report_unsent(hass: HomeAssistant, entry, pending: list, *, sending: bool) -> None:
    """Show a repair issue while unsent charges wait because the log isn't sending."""
    if pending and not sending:
        _LOGGER.warning(
            "Charging log for %s is not sending: %s unsent charge(s) are kept until it is",
            entry.title, len(pending),
        )
        _create_issue(hass, entry, ISSUE_UNSENT, count=str(len(pending)))
    else:
        ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_UNSENT}_{entry.entry_id}")


class _BuildError(Exception):
    """The charge couldn't be prepared for sending (e.g. Spritmonitor couldn't be read)."""


class _AuthError(_BuildError):
    """Spritmonitor refused the token while the charge was being prepared."""


def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
