"""Second review pass: NEW findings. Each test asserts the CORRECT behaviour (failure = bug)."""
import asyncio
import pytest
from datetime import timedelta
from tests.test_review_repros_orig_pass1 import *
from tests.test_review_repros_orig_pass1 import _async_component
import tests.test_review_repros_orig_pass1 as _s
for _n in [n for n in dir(_s) if n.startswith("test_")]:
    globals().pop(_n, None)
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.helpers.storage import Store

SRC = {
    "soc": ("sensor.car_a_soc", "40"),
    "price": ("sensor.zonneplan_price", None),
    "location": ("device_tracker.car_a", "home"),
    "connection": ("binary_sensor.car_a_plugged", "on"),
    "calendar": ("calendar.ev", "off"),
}


def drop(hass, key):
    eid = SRC[key][0]
    old = hass.states.get(eid)
    hass.states.async_set(eid, "unavailable", {"restored": True})
    return old


def back(hass, old):
    hass.states.async_set(old.entity_id, old.state, old.attributes)


async def sw(hass, service, eid="switch.wallbox"):
    await hass.services.async_call("switch", service, {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()


# --- R1 restart mid-slot while a source is still loading
@pytest.mark.parametrize("key", list(SRC))
async def test_R1_restart_midslot_source_loading_keeps_charging(hass, freezer, key):
    freezer.move_to(T0)
    entry, cnt = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    c = await setup(hass, entry)
    await cyc(hass, c)
    assert on(hass) == "on" and c._charger.started_by_us
    await hass.config_entries.async_unload(entry.entry_id)
    old = drop(hass, key)
    cnt["fail"] = key == "calendar"
    offs = listen(hass, "switch", "turn_off")
    c = await setup(hass, entry)
    await cyc(hass, c)
    cnt["fail"] = False
    back(hass, old)
    await cyc(hass, c, 2)
    assert offs == [], f"charger stopped mid-slot during startup ({key})"


# --- R2 user switched the charger off, restart while a source is loading
@pytest.mark.parametrize("key", list(SRC))
async def test_R2_restart_keeps_user_stop(hass, freezer, key):
    freezer.move_to(T0)
    entry, cnt = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    c = await setup(hass, entry)
    await cyc(hass, c)
    await sw(hass, "turn_off")
    await cyc(hass, c, 2)
    assert on(hass) == "off"
    await hass.config_entries.async_unload(entry.entry_id)
    old = drop(hass, key)
    cnt["fail"] = key == "calendar"
    c = await setup(hass, entry)
    await cyc(hass, c)
    cnt["fail"] = False
    back(hass, old)
    await cyc(hass, c, 2)
    assert on(hass) == "off", f"user stop undone ({key})"


# --- R3 blip while running, no restart
@pytest.mark.parametrize("user_off", [True, False])
@pytest.mark.parametrize("key", list(SRC))
async def test_R3_source_blip_midslot(hass, freezer, key, user_off):
    freezer.move_to(T0)
    entry, cnt = await make(hass, [ev(T0 + timedelta(hours=12))], prices=CHEAP)
    c = await setup(hass, entry)
    await cyc(hass, c)
    if user_off:
        await sw(hass, "turn_off")
        await cyc(hass, c, 2)
        assert on(hass) == "off"
    offs, ons = listen(hass, "switch", "turn_off"), listen(hass, "switch", "turn_on")
    old = drop(hass, key)
    cnt["fail"] = key == "calendar"
    await cyc(hass, c)
    cnt["fail"] = False
    back(hass, old)
    await cyc(hass, c, 2)
    assert offs == [] and ons == [], f"offs={len(offs)} ons={len(ons)}"


# --- R4 stale P1 value
async def test_R4_p1_outage_ends_solar_charging(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP)
    hass.states.async_set("sensor.p1_net", "-9000", {"unit_of_measurement": "W"})
    c = await setup(hass, entry)
    c.settings.solar_enabled = True
    await cyc(hass, c, 2)
    assert on(hass) == "on"
    hass.states.async_set("sensor.p1_net", "unavailable")
    for _ in range(8):
        freezer.tick(timedelta(hours=1))
        await cyc(hass, c)
    assert on(hass) == "off", "still solar-charging on an 8 h old P1 reading"


# --- R5 stale SoC
async def test_R5_soc_outage_does_not_overcharge(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=10))], prices=[0.1] * 30, soc=75)
    c = await setup(hass, entry)
    await cyc(hass, c)
    hass.states.async_set("sensor.car_a_soc", "unavailable")
    hass.states.async_set("sensor.wallbox_power", "0", {"unit_of_measurement": "W"})
    freezer.tick(timedelta(minutes=40))
    await cyc(hass, c)
    assert on(hass) == "on"
    assert c.snapshot.mode != "target_reached"
    hass.states.async_set("sensor.car_a_soc", "80", {"unit_of_measurement": "%"})
    await cyc(hass, c, 2)
    assert on(hass) == "off"


# --- R6 release on a slow charger switch
class SlowSwitch(FakeSwitch):
    sent = 0

    async def async_turn_off(self, **kw):
        type(self).sent += 1

    async def async_turn_on(self, **kw):
        self._attr_is_on = True
        self.async_write_ha_state()


async def slow_entry(hass, **kw):
    SlowSwitch.sent = 0
    entry, cnt = await make(hass, [ev(T0 + timedelta(hours=12))], {"charger_switch": "switch.slow"}, prices=CHEAP, **kw)
    comp = await _async_component(hass, "switch")
    e = SlowSwitch("switch.slow", False)
    await comp.async_add_entities([e])
    await hass.async_block_till_done()
    return entry


async def test_R6_leave_home_slow_charger_bounded_stop(hass, freezer):
    freezer.move_to(T0)
    entry = await slow_entry(hass)
    c = await setup(hass, entry)
    await cyc(hass, c)
    assert hass.states.get("switch.slow").state == "on" and c._charger.started_by_us
    hass.states.async_set("device_tracker.car_a", "not_home")
    for _ in range(30):  # 5 minutes of P1 updates
        freezer.tick(timedelta(seconds=10))
        await cyc(hass, c)
    print("turn_off calls", SlowSwitch.sent)
    assert SlowSwitch.sent <= 3


async def test_R7_remove_entry_slow_charger_restores_current(hass, freezer):
    freezer.move_to(T0)
    entry = await slow_entry(hass)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.wallbox_current", "value": 8}, blocking=True)
    c = await setup(hass, entry)
    await cyc(hass, c, 2)
    assert float(hass.states.get("number.wallbox_current").state) == 16
    async def _respond_after_retry(delay, result=None):
        freezer.tick(timedelta(seconds=delay))
        if SlowSwitch.sent >= 2:
            state = hass.states.get("switch.slow")
            hass.states.async_set("switch.slow", "off", state.attributes if state else {})
        return result

    import custom_components.chargeplan.charger_controller as charger_mod

    original_sleep = getattr(charger_mod, "asyncio", None)
    if original_sleep is not None:
        charger_mod.asyncio.sleep = _respond_after_retry
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get("number.wallbox_current").state) == 8
    assert SlowSwitch.sent <= 3
    assert hass.states.get("switch.slow").state == "off"


# --- R8 calendar failures
@pytest.mark.parametrize("case", ["startup", "entity_unavailable", "deadline_passed"])
async def test_R8_calendar_failure_backoff(hass, freezer, case):
    freezer.move_to(T0)
    entry, cnt = await make(hass, [ev(T0 + timedelta(hours=1 if case == "deadline_passed" else 12))], prices=CHEAP)
    if case == "startup":
        cnt["fail"] = True
    c = await setup(hass, entry)
    cnt["fail"] = True
    if case == "entity_unavailable":
        hass.states.async_set("calendar.ev", "unavailable")
        await hass.async_block_till_done()
    if case == "deadline_passed":
        freezer.tick(timedelta(hours=1, minutes=1))
    cnt["n"] = 0
    for _ in range(20):
        freezer.tick(timedelta(seconds=10))
        await cyc(hass, c)
    assert cnt["n"] <= 2, f"{cnt['n']} get_events calls in 200 s"


# --- R9 number entity persisted
@pytest.mark.parametrize("name,val", [("fallback_minimum_soc", 70), ("boost_target_soc", 90), ("max_charging_current", 10)])
async def test_R9_number_survives_restart(hass, freezer, name, val):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"boost_target_soc": "80"}, prices=CHEAP)
    await setup(hass, entry)
    eid = f"number.car_a_{name}"
    await hass.services.async_call("number", "set_value", {"entity_id": eid, "value": val}, blocking=True)
    await hass.async_block_till_done()
    assert float(hass.states.get(eid).state) == val
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(eid).state) == val


# --- R10 user lowers the car limit; next slot transition
async def test_R10_user_lowered_limit_survives_slot_change(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12), 100)], {"car_charge_limit_entity": "number.car_limit"},
                          prices=[0.9, 0.01] + [0.9] * 3 + [0.01] * 5 + [0.9] * 20)
    await add_limit(hass, 80)
    c = await setup(hass, entry)
    c.settings.auto_raise_enabled = True
    await cyc(hass, c, 2)
    assert float(hass.states.get("number.car_limit").state) == 100
    await hass.services.async_call("number", "set_value", {"entity_id": "number.car_limit", "value": 80}, blocking=True)
    await cyc(hass, c, 2)
    assert float(hass.states.get("number.car_limit").state) == 80
    before = c.snapshot.charging
    seen = {before}
    for _ in range(8):
        freezer.tick(timedelta(minutes=60))
        await cyc(hass, c, 2)
        seen.add(c.snapshot.charging)
    print(seen)
    assert float(hass.states.get("number.car_limit").state) == 80


# --- R11 delayed top-off: README says raise only when the top-off window starts
async def test_R11_hold_phase_does_not_raise_car_limit_to_full(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=20), 100)], {"car_charge_limit_entity": "number.car_limit"}, prices=CHEAP)
    await add_limit(hass, 80)
    c = await setup(hass, entry)
    c.settings.auto_raise_enabled = True
    c.settings.delayed_top_off_enabled = True
    await cyc(hass, c, 2)
    print(c.snapshot.mode, c.snapshot.hold_soc, c.snapshot.top_off_start)
    assert c.snapshot.hold_soc == 80
    assert float(hass.states.get("number.car_limit").state) == 80


# --- R12 cleared optional fields
async def opt(hass, entry, step, data):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": step})
    r = await hass.config_entries.options.async_configure(r["flow_id"], data)
    await hass.async_block_till_done()
    return r

CH = {"charger_switch": "switch.wallbox", "phases": 3, "voltage": 230, "charging_efficiency": 0.9}


async def test_R12_cleared_stop_manual_uses_default_true(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"stop_manual_charging": True}, prices=CHEAP)
    await setup(hass, entry)
    r = await opt(hass, entry, "charger", CH)
    assert r["type"] == "create_entry"
    c = entry.runtime_data
    await sw(hass, "turn_on")
    await cyc(hass, c, 2)
    print(repr(entry.options.get("stop_manual_charging")))
    assert on(hass) == "off"


async def test_R13_cleared_phase_value_number_entity(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], {"phase_mode_entity": "number.phase", "phase_3_value": "3"}, prices=CHEAP)
    comp = await _async_component(hass, "number")
    n = FakeNumber("number.phase", 1)
    n._attr_native_min_value = 1
    await comp.async_add_entities([n])
    await hass.async_block_till_done()
    await setup(hass, entry)
    r = await opt(hass, entry, "charger", {**CH, "phase_mode_entity": "number.phase"})
    assert r["type"] == "create_entry"
    c = entry.runtime_data
    await cyc(hass, c)
    print(c.last_update_success, repr(c.last_exception), on(hass))
    assert c.last_update_success and on(hass) == "on"


# --- R14 climate: user switched off; restart while location loads, window still active
@pytest.mark.parametrize("user_off", [True, False])
@pytest.mark.parametrize("key", ["location", "connection", "calendar"])
async def test_R14_climate_restart(hass, freezer, key, user_off):
    freezer.move_to(T0)
    entry, cnt = await make(hass, [ev(T0 + timedelta(minutes=18), 80)], {"precondition_entity": "climate.car"}, prices=CHEAP, soc=85)
    await async_add_fake_entities(hass, climates=["climate.car"])
    c = await setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.car_a_preconditioning_enabled"}, blocking=True)
    await cyc(hass, c, 2)
    assert hass.states.get("climate.car").state == "heat"
    if user_off:
        await hass.services.async_call("climate", "turn_off", {"entity_id": "climate.car"}, blocking=True)
        await cyc(hass, c, 2)
        assert hass.states.get("climate.car").state == "off"
    await hass.config_entries.async_unload(entry.entry_id)
    old = drop(hass, key)
    cnt["fail"] = key == "calendar"
    calls = listen(hass, "climate", "turn_on"), listen(hass, "climate", "turn_off")
    c = await setup(hass, entry)
    await cyc(hass, c)
    cnt["fail"] = False
    back(hass, old)
    await cyc(hass, c, 2)
    print("on/off calls", [len(x) for x in calls])
    assert calls == ([], [])


# --- R15 disk writes while solar modulates
async def test_R15_solar_modulation_disk_writes(hass, freezer, monkeypatch):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP)
    hass.states.async_set("sensor.p1_net", "-9000", {"unit_of_measurement": "W"})
    c = await setup(hass, entry)
    c.settings.solar_enabled = True
    await cyc(hass, c, 2)
    writes = []
    orig = Store.async_save

    async def save(self, data):
        writes.append(self.key)
        await orig(self, data)
    monkeypatch.setattr(Store, "async_save", save)
    for i in range(60):  # 10 min of 10 s P1 telegrams
        freezer.tick(timedelta(seconds=10))
        hass.states.async_set("sensor.wallbox_power", "7000", {"unit_of_measurement": "W"})
        hass.states.async_set("sensor.p1_net", str(-1000 if i % 2 else 0), {"unit_of_measurement": "W"})
        await cyc(hass, c)
    print("writes in 10 min", len(writes))
    assert len(writes) <= 10


# --- R16 warnings visible while price sensor is down
async def test_R16_failsafe_state_visible_when_price_missing(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=5))], prices=[0.3] * 30)
    hass.states.async_set("sensor.zonneplan_price", "unavailable")
    c = await setup(hass, entry)
    await cyc(hass, c, 2)
    print(on(hass), hass.states.get("sensor.car_a_charging_mode").state, hass.states.get("binary_sensor.car_a_schedule_warning").state)
    assert hass.states.get("sensor.car_a_charging_mode").state == "failsafe"
    assert hass.states.get("binary_sensor.car_a_schedule_warning").state == "on"


async def test_R17_source_outage_is_logged_once(hass, freezer, caplog):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=40))], prices=[0.3] * 50)
    c = await setup(hass, entry)
    caplog.clear()
    hass.states.async_set("sensor.zonneplan_price", "unavailable")
    await cyc(hass, c, 5)
    logs = [r for r in caplog.records if "chargeplan" in r.name and r.levelname in ("INFO", "WARNING", "ERROR")]
    print([r.getMessage() for r in logs])
    assert len(logs) == 1


async def test_R18_stored_efficiency_percent_reaches_target(hass, freezer):
    """A10 follow-up: an entry saved by v0.2.4 with efficiency 90."""
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=2))], {"charging_efficiency": 90}, prices=[0.3, 0.1] + [0.3] * 28, soc=40)
    c = await setup(hass, entry)
    await cyc(hass, c)
    print(c.snapshot.mode, c.snapshot.warnings)
    assert on(hass) == "on"
