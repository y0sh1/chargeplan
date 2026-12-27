"""Tests for solar surplus charging."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.ev_charge_planner.solar import (
    SolarController,
    apply_pv_bound,
    charging_current_a,
    evaluate_solar,
    grid_power_w,
    select_phases,
    surplus_w,
)

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def test_surplus_from_net_and_split_sensors() -> None:
    assert grid_power_w(net_w=-2000) == -2000
    assert grid_power_w(import_w=100, export_w=1800) == -1700
    assert surplus_w(-2000, 500) == 2500
    assert surplus_w(12270, 0) == 0.0
    assert apply_pv_bound(2500, 1800) == 1800
    assert apply_pv_bound(-100, 1800) == 0.0
    assert apply_pv_bound(2500, 0.0) == 0.0
    assert apply_pv_bound(2500, None) == 2500


def test_current_clamped_to_min_max() -> None:
    assert charging_current_a(500, 1, 230, 6, 16) == 6
    assert charging_current_a(10000, 1, 230, 6, 16) == 16
    assert charging_current_a(2300, 1, 230, 6, 16) == 10


def test_hysteresis_and_min_on_off() -> None:
    controller = SolarController(
        start_threshold_w=1400,
        stop_threshold_w=1200,
        min_on=timedelta(seconds=60),
        min_off=timedelta(seconds=60),
        smoothing_samples=1,
        configured_phases=1,
    )
    first = evaluate_solar(
        controller, now=NOW, p_grid=-2000, p_ev=0, p_pv=None, phase_switching=False
    )
    assert first.should_charge is True
    still_on = evaluate_solar(
        controller,
        now=NOW + timedelta(seconds=10),
        p_grid=200,
        p_ev=0,
        p_pv=None,
        phase_switching=False,
    )
    assert still_on.should_charge is True
    stopped = evaluate_solar(
        controller,
        now=NOW + timedelta(seconds=70),
        p_grid=200,
        p_ev=0,
        p_pv=None,
        phase_switching=False,
    )
    assert stopped.should_charge is False
    assert stopped.surplus_w == 0.0
    assert stopped.effective_surplus_w == 0.0


def test_import_reports_zero_surplus_and_does_not_drag_average() -> None:
    controller = SolarController(
        start_threshold_w=1400,
        stop_threshold_w=1200,
        min_on=timedelta(seconds=0),
        min_off=timedelta(seconds=0),
        smoothing_samples=3,
        configured_phases=1,
    )
    importing = evaluate_solar(
        controller, now=NOW, p_grid=12270, p_ev=0, p_pv=None, phase_switching=False
    )
    assert importing.surplus_w == 0.0
    assert importing.effective_surplus_w == 0.0
    assert importing.should_charge is False

    evaluate_solar(
        controller,
        now=NOW + timedelta(seconds=1),
        p_grid=12270,
        p_ev=0,
        p_pv=None,
        phase_switching=False,
    )
    recovered = evaluate_solar(
        controller,
        now=NOW + timedelta(seconds=2),
        p_grid=-2000,
        p_ev=0,
        p_pv=None,
        phase_switching=False,
    )
    assert recovered.surplus_w == 2000
    assert recovered.effective_surplus_w == 2000 / 3
    assert recovered.effective_surplus_w > 0


def test_stop_hysteresis_with_zero_surplus() -> None:
    controller = SolarController(
        start_threshold_w=1400,
        stop_threshold_w=1200,
        min_on=timedelta(seconds=0),
        min_off=timedelta(seconds=0),
        smoothing_samples=1,
        configured_phases=1,
    )
    started = evaluate_solar(
        controller, now=NOW, p_grid=-2000, p_ev=0, p_pv=None, phase_switching=False
    )
    assert started.should_charge is True
    stopped = evaluate_solar(
        controller,
        now=NOW + timedelta(seconds=1),
        p_grid=500,
        p_ev=0,
        p_pv=None,
        phase_switching=False,
    )
    assert stopped.effective_surplus_w == 0.0
    assert stopped.effective_surplus_w < controller.stop_threshold_w
    assert stopped.should_charge is False


def test_zero_pv_caps_export_surplus() -> None:
    controller = SolarController(
        start_threshold_w=1400,
        stop_threshold_w=1200,
        min_on=timedelta(seconds=0),
        min_off=timedelta(seconds=0),
        smoothing_samples=1,
        configured_phases=1,
    )
    capped = evaluate_solar(
        controller, now=NOW, p_grid=-2500, p_ev=0, p_pv=0.0, phase_switching=False
    )
    assert capped.surplus_w == 2500
    assert capped.effective_surplus_w == 0.0
    assert capped.should_charge is False


def test_phase_selection_and_cooldown() -> None:
    assert (
        select_phases(
            2000,
            configured_phases=3,
            voltage=230,
            min_current=6,
            current_phases=1,
            last_switch=None,
            now=NOW,
            cooldown=timedelta(seconds=300),
        )
        == 1
    )
    assert (
        select_phases(
            5000,
            configured_phases=3,
            voltage=230,
            min_current=6,
            current_phases=1,
            last_switch=None,
            now=NOW,
            cooldown=timedelta(seconds=300),
        )
        == 3
    )
    assert (
        select_phases(
            5000,
            configured_phases=3,
            voltage=230,
            min_current=6,
            current_phases=1,
            last_switch=NOW,
            now=NOW + timedelta(seconds=30),
            cooldown=timedelta(seconds=300),
        )
        == 1
    )
