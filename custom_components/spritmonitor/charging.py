"""Charge detection for the charging log.

Plain Python with no Home Assistant imports, so every rule can be unit tested on its own. The
charging log feeds readings in as they arrive (energy meter, odometer, battery level, plug,
the car's own "energy of the last charge" figure) and gets back the charges that have finished.

The rules:

- A charge opens on the first sign of charging while the car stands still: the energy meter
  moves or the battery level rises. With a plug sensor, signs only count while the car is
  plugged in, so another car on a shared wallbox isn't logged.
- The car's own per-charge energy figure only counts while a charge is open, or if it changed
  just before one opened (a car often reports both at once). A figure that arrives late, after
  the car has driven off, doesn't open a charge at the next stop. A figure from just before the
  charge is only provisional: if the car reports another figure during the charge, that one
  replaces it rather than being added, since the earlier one may be a previous charge's late
  figure.
- A charge closes when the car drives off (the odometer moves). Pausing, unplugging and
  plugging back in, or a top-up a few hours later, all stay one charge while the car is parked.
- Energy is measured, never estimated: the meter's increase during the charge, otherwise the
  car's per-charge figure. That figure usually covers one session only, so when a charge has
  several (a drop in the figure, or a plug-in with a plug sensor, starts a new one), the
  sessions are added up. Battery level x capacity is never used.
- Readings that can't be trusted are ignored: unavailable values, a battery level or odometer
  of 0, an odometer going backwards, and meter jumps bigger than any battery or that would need
  an impossible charging power. Energy the meter counted while the car also moved (for example while Home Assistant
  was offline) can't be placed in a charge, so it isn't counted at all.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import hashlib

# The odometer has to rise by more than this (in the sensor's own unit) to count as moving
ODOMETER_TOLERANCE = 0.5
# A meter increase that would need more power than this is a glitch, not a charge (kW)
MAX_CHARGING_POWER_KW = 400
# A single meter step larger than this is a glitch (kWh); no car battery holds more
MAX_STEP_KWH = 250
# A battery rise smaller than this many percentage points isn't a sign of charging
BATTERY_RISE_MIN = 1
# A charge counts as full from this battery level (%)
FULL_BATTERY_LEVEL = 99
# Battery rise (percentage points) from which a charge without measured energy is reported
NO_ENERGY_REPORT_RISE = 3
# A change of the car's per-charge figure counts for a charge that opens within this time
VEHICLE_FIGURE_WINDOW = timedelta(minutes=15)
# Meter readings further apart than this don't count as charging time in between
CHARGING_GAP = timedelta(minutes=60)

SOURCE_WALLBOX = "wallbox"
SOURCE_VEHICLE = "vehicle"

SKIP_BELOW_MINIMUM = "below_minimum"
SKIP_NO_ENERGY = "no_measured_energy"


def make_clientid(seed: str, start: datetime) -> str:
    """The clientid of a charge: 32 hex digits, the same for every send of that charge."""
    return hashlib.md5(f"{seed}:{start.isoformat()}".encode()).hexdigest()


def _dt(value: str | datetime | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


@dataclass
class OpenCharge:
    """A charge that has started and hasn't closed yet."""

    clientid: str
    start: datetime
    last_activity: datetime
    odometer: float | None = None
    energy_kwh: float = 0.0
    battery_start: float | None = None
    battery_end: float | None = None
    vehicle_energy_baseline: float | None = None
    # The car's per-charge figure: sessions already finished, and the current session's value
    vehicle_sessions_kwh: float = 0.0
    vehicle_session_kwh: float | None = None
    # A plug-in during the charge: the car's next figure belongs to a new session
    vehicle_new_session: bool = False
    # The session's figure arrived just before the charge opened, so it may belong to an
    # earlier charge: a figure reported during the charge replaces it instead of adding to it
    vehicle_session_provisional: bool = False
    # Cost of the metered energy at the price per kWh of the moment, and how much of it was priced
    priced_cost: float = 0.0
    priced_kwh: float = 0.0
    # Without a meter, the battery level's rises show when the energy went in: each rise weighted
    # by the price at that moment, and the rise that was priced (percentage points)
    priced_rise_cost: float = 0.0
    priced_rise: float = 0.0
    # Increase of a cost sensor (e.g. the charger's session cost) during the charge
    metered_cost: float = 0.0
    # Time the meter was moving, in minutes, and the energy metered in that time
    charging_minutes: float = 0.0
    timed_kwh: float = 0.0

    @property
    def vehicle_energy_kwh(self) -> float | None:
        if self.vehicle_session_kwh is None:
            return None
        return round(self.vehicle_sessions_kwh + self.vehicle_session_kwh, 3)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["start"] = _iso(self.start)
        data["last_activity"] = _iso(self.last_activity)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> OpenCharge:
        data = dict(data)
        data["start"] = _dt(data["start"])
        data["last_activity"] = _dt(data["last_activity"])
        return cls(**data)


@dataclass
class ClosedCharge:
    """A finished charge: either one to log, or one that was skipped and why."""

    clientid: str
    start: datetime
    end: datetime
    odometer: float | None
    energy_kwh: float | None
    source: str | None
    battery_start: float | None
    battery_end: float | None
    skip_reason: str | None = None
    # Cost at the price per kWh of the moment (wallbox charges only), and from a cost sensor
    priced_cost: float | None = None
    metered_cost: float | None = None
    # Minutes the wallbox was charging and its average power in kW (wallbox charges only)
    charging_minutes: int | None = None
    charging_power: float | None = None

    @property
    def is_full(self) -> bool:
        return self.battery_end is not None and self.battery_end >= FULL_BATTERY_LEVEL


@dataclass
class ChargeTracker:
    """Follows one car's readings and works out its charges."""

    seed: str
    min_kwh: float = 0.5
    has_plug: bool = False
    meter: float | None = None
    meter_time: datetime | None = None
    meter_odometer: float | None = None
    odometer: float | None = None
    battery: float | None = None
    plugged: bool | None = None
    vehicle_energy: float | None = None
    # Whether the meter reading is live (watched since start-up), rather than stored from before a
    # restart. Only a live meter that didn't change while the car drove is still a valid baseline.
    meter_live: bool = False
    # Price per kWh right now, and a cost sensor that counts up while charging
    price: float | None = None
    cost_meter: float | None = None
    cost_meter_odometer: float | None = None
    # A change of the car's figure seen while no charge was open: (previous value, time, odometer)
    vehicle_change: tuple[float, datetime, float | None] | None = None
    open: OpenCharge | None = None
    _closed: list[ClosedCharge] = field(default_factory=list, repr=False)

    # --- persistence -------------------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "meter": self.meter,
            "meter_time": _iso(self.meter_time),
            "meter_odometer": self.meter_odometer,
            "odometer": self.odometer,
            "battery": self.battery,
            "plugged": self.plugged,
            "vehicle_energy": self.vehicle_energy,
            "price": self.price,
            "cost_meter": self.cost_meter,
            "cost_meter_odometer": self.cost_meter_odometer,
            "vehicle_change": [
                self.vehicle_change[0], _iso(self.vehicle_change[1]), self.vehicle_change[2]
            ] if self.vehicle_change else None,
            "open": self.open.to_dict() if self.open else None,
        }

    @classmethod
    def from_dict(cls, data: dict | None, *, seed: str, min_kwh: float, has_plug: bool) -> ChargeTracker:
        tracker = cls(seed=seed, min_kwh=min_kwh, has_plug=has_plug)
        if not data:
            return tracker
        tracker.meter = data.get("meter")
        tracker.meter_time = _dt(data.get("meter_time"))
        tracker.meter_odometer = data.get("meter_odometer")
        tracker.odometer = data.get("odometer")
        tracker.battery = data.get("battery")
        tracker.plugged = data.get("plugged") if has_plug else None
        tracker.vehicle_energy = data.get("vehicle_energy")
        tracker.price = data.get("price")
        tracker.cost_meter = data.get("cost_meter")
        tracker.cost_meter_odometer = data.get("cost_meter_odometer")
        if change := data.get("vehicle_change"):
            tracker.vehicle_change = (change[0], _dt(change[1]), change[2])
        if data.get("open"):
            tracker.open = OpenCharge.from_dict(data["open"])
        return tracker

    # --- readings --------------------------------------------------------------------------
    # Each returns the charges that closed because of the reading (usually none).

    def update_odometer(self, value: float | None, now: datetime) -> list[ClosedCharge]:
        if value is None or value <= 0:
            return []
        if self.odometer is None:
            self.odometer = value
            if self.open and self.open.odometer is None:
                self.open.odometer = value
            return []
        if value - self.odometer <= ODOMETER_TOLERANCE:
            # Unchanged, rounding noise, or a glitch going backwards: keep the last position
            return []
        if self.open:
            self._close(now)
        self.odometer = value
        if self.meter_live:
            # The meter was watched during the drive and didn't change, so its reading still holds
            self.meter_odometer = value
        return self._take_closed()

    def update_plug(self, plugged: bool | None, now: datetime) -> list[ClosedCharge]:
        if self.has_plug and plugged is not None:
            if plugged and self.plugged is False and self.open:
                self.open.vehicle_new_session = True
            self.plugged = plugged
        return []

    def update_battery(self, value: float | None, now: datetime) -> list[ClosedCharge]:
        if value is None or value <= 0 or value > 100:
            return []
        previous = self.battery
        self.battery = value
        if self.open:
            self.open.battery_end = max(self.open.battery_end or value, value)
            if previous is not None and value - previous >= BATTERY_RISE_MIN:
                self.open.last_activity = now
                self._price_rise(self.open, value - previous)
            return []
        if previous is not None and value - previous >= BATTERY_RISE_MIN and self._may_charge():
            charge = self._open(now)
            charge.battery_start = previous
            charge.battery_end = value
            self._price_rise(charge, value - previous)
        return []

    def _price_rise(self, charge: OpenCharge, rise: float) -> None:
        if self.price is not None:
            charge.priced_rise_cost += rise * self.price
            charge.priced_rise += rise

    def update_vehicle_energy(self, value_kwh: float | None, now: datetime) -> list[ClosedCharge]:
        """The car's own "energy of the last charge" figure."""
        if value_kwh is None or value_kwh < 0:
            return []
        previous = self.vehicle_energy
        self.vehicle_energy = value_kwh
        if previous is None or value_kwh == previous:
            return []
        if self.open:
            self._add_vehicle_figure(self.open, value_kwh, now)
        elif self._may_charge():
            # Kept briefly: the battery rise of the same charge may arrive just after it.
            # A figure that arrives late, after the car drove off, is dropped instead of
            # opening a charge at the next stop.
            self.vehicle_change = (previous, now, self.odometer)
        return []

    def update_meter(self, value_kwh: float | None, now: datetime) -> list[ClosedCharge]:
        """The wallbox or energy meter reading, in kWh."""
        if value_kwh is None or value_kwh < 0:
            # Unavailable: what the meter does meanwhile isn't seen
            self.meter_live = False
            return []
        previous, previous_time, previous_odometer = self.meter, self.meter_time, self.meter_odometer
        self.meter, self.meter_time, self.meter_odometer = value_kwh, now, self.odometer
        self.meter_live = True
        if previous is None:
            return []
        delta = value_kwh - previous
        if delta < 0:
            # The meter was reset (e.g. a per-session counter): count from zero again
            delta = value_kwh
        if delta <= 0:
            return []
        if self._moved_since(previous_odometer):
            # The car drove between the two readings, so this energy can't be placed in a charge
            return []
        if delta > MAX_STEP_KWH:
            # More than any car battery holds: a meter glitch (e.g. a lifetime counter reading 0)
            return []
        if previous_time is not None:
            hours = max((now - previous_time).total_seconds() / 3600, 1 / 3600)
            if delta / hours > MAX_CHARGING_POWER_KW:
                return []
        if not self._may_charge():
            return []
        charge = self.open or self._open(now)
        charge.energy_kwh = round(charge.energy_kwh + delta, 3)
        charge.last_activity = now
        if self.price is not None:
            charge.priced_cost += delta * self.price
            charge.priced_kwh += delta
        if previous_time is not None and now - previous_time <= CHARGING_GAP:
            charge.charging_minutes += (now - previous_time).total_seconds() / 60
            charge.timed_kwh += delta
        return []

    def update_price(self, value: float | None, now: datetime) -> list[ClosedCharge]:
        """The price per kWh right now (e.g. a tariff sensor); applies to energy metered from now on."""
        if value is not None and value >= 0:
            self.price = value
        return []

    def update_cost_meter(self, value: float | None, now: datetime) -> list[ClosedCharge]:
        """A cost sensor that counts up while charging (a session cost, or a running total)."""
        if value is None or value < 0:
            return []
        previous, previous_odometer = self.cost_meter, self.cost_meter_odometer
        self.cost_meter, self.cost_meter_odometer = value, self.odometer
        if previous is None or self.open is None:
            return []
        delta = value - previous
        if delta < 0:
            delta = value  # a new session started from zero
        if delta > 0 and not self._moved_since(previous_odometer):
            self.open.metered_cost = round(self.open.metered_cost + delta, 2)
        return []

    # --- internals --------------------------------------------------------------------------

    def _may_charge(self) -> bool:
        # An unknown plug state (e.g. the sensor is unavailable) doesn't block a charge
        return not (self.has_plug and self.plugged is False)

    def _moved_since(self, odometer: float | None) -> bool:
        return (
            odometer is not None
            and self.odometer is not None
            and self.odometer - odometer > ODOMETER_TOLERANCE
        )

    def _open(self, now: datetime) -> OpenCharge:
        self.open = OpenCharge(
            clientid=make_clientid(self.seed, now),
            start=now,
            last_activity=now,
            odometer=self.odometer,
            battery_start=self.battery,
            battery_end=self.battery,
            vehicle_energy_baseline=self.vehicle_energy,
        )
        change, self.vehicle_change = self.vehicle_change, None
        if change is not None:
            previous, changed_at, odometer = change
            if now - changed_at <= VEHICLE_FIGURE_WINDOW and not self._moved_since(odometer):
                # The car reported this charge's figure just before the charge was seen
                self.open.vehicle_energy_baseline = previous
                self.open.vehicle_session_kwh = self.vehicle_energy
                self.open.vehicle_session_provisional = True
        return self.open

    @staticmethod
    def _add_vehicle_figure(charge: OpenCharge, value: float, now: datetime) -> None:
        if charge.vehicle_session_kwh is not None and not charge.vehicle_session_provisional and (
            charge.vehicle_new_session or value < charge.vehicle_session_kwh
        ):
            # A new session (after a re-plug, or the figure dropped): bank the last one
            charge.vehicle_sessions_kwh = round(charge.vehicle_sessions_kwh + charge.vehicle_session_kwh, 3)
        charge.vehicle_session_kwh = value
        charge.vehicle_new_session = False
        charge.vehicle_session_provisional = False
        charge.last_activity = now

    def _close(self, now: datetime) -> None:
        charge, self.open = self.open, None
        energy, source = None, None
        if charge.energy_kwh > 0:
            energy, source = charge.energy_kwh, SOURCE_WALLBOX
        elif charge.vehicle_energy_kwh:
            energy, source = charge.vehicle_energy_kwh, SOURCE_VEHICLE

        skip = None
        if energy is None:
            rise = (charge.battery_end or 0) - (charge.battery_start or charge.battery_end or 0)
            if rise < NO_ENERGY_REPORT_RISE:
                # Nothing suggests there was a real charge (e.g. a battery level wobble)
                return
            skip = SKIP_NO_ENERGY
        elif energy < self.min_kwh:
            skip = SKIP_BELOW_MINIMUM

        wallbox = source == SOURCE_WALLBOX
        # The first reading of each session has no known start, so the power comes from the
        # energy metered between readings, and the duration from the power
        power = minutes = None
        if wallbox and charge.charging_minutes > 0 and energy:
            power = charge.timed_kwh / (charge.charging_minutes / 60)
            if 0 < power <= MAX_CHARGING_POWER_KW:
                minutes = round(energy / power * 60)
                power = round(power, 1)
            else:
                power = None
        self._closed.append(
            ClosedCharge(
                clientid=charge.clientid,
                start=charge.start,
                end=charge.last_activity,
                odometer=charge.odometer,
                energy_kwh=energy,
                source=source,
                battery_start=charge.battery_start,
                battery_end=charge.battery_end,
                skip_reason=skip,
                priced_cost=self._priced_cost(charge, energy, wallbox),
                metered_cost=charge.metered_cost or None,
                charging_minutes=minutes or None,
                charging_power=power,
            )
        )

    @staticmethod
    def _priced_cost(charge: OpenCharge, energy: float | None, wallbox: bool) -> float | None:
        """The charge's cost at the price per kWh of the moment the energy went in.

        With the wallbox's meter, each metered kWh at its price. With only the car's figure, the
        average price weighted by the battery level's rises, as those show when the car charged
        (a charge waiting for a cheap slot is priced at the slot's rate, not the plug-in time's).
        Energy that came in before a price was known is costed at the average price.
        """
        if not energy:
            return None
        if wallbox and charge.priced_kwh > 0:
            return round(charge.priced_cost / charge.priced_kwh * energy, 2)
        if not wallbox and charge.priced_rise > 0:
            return round(charge.priced_rise_cost / charge.priced_rise * energy, 2)
        return None

    def _take_closed(self) -> list[ClosedCharge]:
        closed, self._closed = self._closed, []
        return closed
