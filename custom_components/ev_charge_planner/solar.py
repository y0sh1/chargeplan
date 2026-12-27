"""Solar surplus calculation, hysteresis, current, and phase selection."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass(slots=True)
class SolarDecision:
    """Desired solar charging action. The charger controller applies it."""

    should_charge: bool
    current_a: int | None
    phases: int
    surplus_w: float
    effective_surplus_w: float


@dataclass
class SolarController:
    """Stateful solar surplus controller with hysteresis and smoothing."""

    start_threshold_w: float
    stop_threshold_w: float
    min_on: timedelta
    min_off: timedelta
    smoothing_samples: int = 3
    voltage: float = 230
    min_current: int = 6
    max_current: int = 16
    configured_phases: int = 3
    phase_switch_cooldown: timedelta = timedelta(seconds=300)
    charging: bool = False
    last_change: datetime | None = None
    last_phase_switch: datetime | None = None
    current_phases: int = 1
    _samples: deque[float] = field(default_factory=deque)

    def __post_init__(self) -> None:
        self._samples = deque(maxlen=max(1, self.smoothing_samples))
        self.current_phases = 1 if self.configured_phases > 1 else self.configured_phases

    def reset(self) -> None:
        """Clear runtime hysteresis state."""
        self.charging = False
        self.last_change = None
        self._samples.clear()


def grid_power_w(
    *,
    net_w: float | None = None,
    import_w: float | None = None,
    export_w: float | None = None,
) -> float | None:
    """Return signed grid power: positive import, negative export."""
    if net_w is not None:
        return net_w
    if import_w is None and export_w is None:
        return None
    return (import_w or 0.0) - (export_w or 0.0)


def surplus_w(p_grid: float, p_ev: float) -> float:
    """Available surplus: exporting plus power already going into the car."""
    return max(0.0, (-p_grid) + p_ev)


def apply_pv_bound(surplus: float, p_pv: float | None) -> float:
    """Cap surplus by PV production when a PV sensor is configured."""
    bounded = surplus if p_pv is None else min(surplus, p_pv)
    return max(0.0, bounded)


def charging_current_a(
    surplus: float,
    phases: int,
    voltage: float,
    min_current: int,
    max_current: int,
) -> int:
    """Match charging current to surplus and clamp to charger limits."""
    if phases <= 0 or voltage <= 0:
        return min_current
    raw = math.floor(surplus / (phases * voltage))
    return max(min_current, min(max_current, raw))


def select_phases(
    surplus: float,
    *,
    configured_phases: int,
    voltage: float,
    min_current: int,
    current_phases: int,
    last_switch: datetime | None,
    now: datetime,
    cooldown: timedelta,
) -> int:
    """Choose 1 or 3 phases from surplus, honouring the switch cooldown."""
    if configured_phases <= 1:
        return 1
    one_phase_min = min_current * voltage
    three_phase_min = min_current * 3 * voltage
    desired = 3 if surplus >= three_phase_min else 1
    if surplus < one_phase_min and current_phases == 1:
        desired = 1
    if desired != current_phases and last_switch is not None and now - last_switch < cooldown:
        return current_phases
    return desired


def evaluate_solar(
    controller: SolarController,
    *,
    now: datetime,
    p_grid: float | None,
    p_ev: float,
    p_pv: float | None,
    phase_switching: bool,
) -> SolarDecision:
    """Update hysteresis state and return the desired solar charging action."""
    if p_grid is None:
        return SolarDecision(
            should_charge=False,
            current_a=None,
            phases=controller.current_phases,
            surplus_w=0.0,
            effective_surplus_w=0.0,
        )

    raw = surplus_w(p_grid, p_ev)
    effective = apply_pv_bound(raw, p_pv)
    controller._samples.append(effective)
    smoothed = max(0.0, sum(controller._samples) / len(controller._samples))

    phases = controller.current_phases
    if phase_switching:
        phases = select_phases(
            smoothed,
            configured_phases=controller.configured_phases,
            voltage=controller.voltage,
            min_current=controller.min_current,
            current_phases=controller.current_phases,
            last_switch=controller.last_phase_switch,
            now=now,
            cooldown=controller.phase_switch_cooldown,
        )
        if phases != controller.current_phases:
            controller.current_phases = phases
            controller.last_phase_switch = now
    else:
        phases = controller.configured_phases
        controller.current_phases = phases

    one_phase_min = controller.min_current * controller.voltage
    can_start = smoothed >= controller.start_threshold_w or (
        phase_switching and smoothed >= one_phase_min
    )
    must_stop = smoothed < controller.stop_threshold_w and not (
        phase_switching and smoothed >= one_phase_min
    )

    if controller.charging:
        on_long_enough = (
            controller.last_change is None or now - controller.last_change >= controller.min_on
        )
        if must_stop and on_long_enough:
            controller.charging = False
            controller.last_change = now
    else:
        off_long_enough = (
            controller.last_change is None or now - controller.last_change >= controller.min_off
        )
        if can_start and off_long_enough:
            controller.charging = True
            controller.last_change = now

    current = None
    if controller.charging:
        current = charging_current_a(
            max(smoothed, 0.0),
            phases,
            controller.voltage,
            controller.min_current,
            controller.max_current,
        )

    return SolarDecision(
        should_charge=controller.charging,
        current_a=current,
        phases=phases,
        surplus_w=raw,
        effective_surplus_w=smoothed,
    )
