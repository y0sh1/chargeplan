import pytest, probatio
from datetime import UTC, datetime, timedelta
from tests.test_review_new_findings_a import *
import tests.test_review_new_findings_a as _n
for _k in [n for n in dir(_n) if n.startswith("test_")]:
    globals().pop(_k, None)
from homeassistant.helpers import config_validation as cv
from homeassistant.config_entries import ConfigEntryState
from custom_components.chargeplan.charger_controller import get_claim

async def test_S1_cleared_stop_manual(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"stop_manual_charging": True}, prices=CHEAP)
    await setup(hass, entry)
    await opt(hass, entry, "charger", CH)
    v = {k: entry.options.get(k) for k in ("stop_manual_charging", "phase_1_value", "phase_3_value", "command_confirmation_minutes")}
    c = entry.runtime_data
    calls = []
    orig = c._charger.async_apply
    async def spy(**kw):
        calls.append(kw["stop_manual"]); await orig(**kw)
    c._charger.async_apply = spy
    await cyc(hass, c)
    print("OUT", v, calls)
    assert calls and calls[-1] is True

@pytest.mark.parametrize("dom", ["number", "select"])
async def test_S2_cleared_phase_value(hass, freezer, dom):
    freezer.move_to(T0)
    eid = f"{dom}.phase"
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=12))], {"phase_mode_entity": eid}, prices=CHEAP)
    hass.states.async_set(eid, "1")
    sent = listen(hass, dom, "set_value" if dom == "number" else "select_option")
    await setup(hass, entry)
    await opt(hass, entry, "charger", {**CH, "phase_mode_entity": eid})
    c = entry.runtime_data
    sent.clear()
    await cyc(hass, c)
    print("OUT", repr(entry.options.get("phase_3_value")), c.last_update_success, repr(c.last_exception), sent, on(hass))
    assert c.last_update_success and on(hass) == "on" and all(x.get("option") != "" for x in sent)

async def test_S3_outage_logged(hass, freezer, caplog):
    freezer.move_to(T0)
    entry, _ = await make(hass, [ev(T0 + timedelta(hours=40))], prices=[0.3] * 50)
    c = await setup(hass, entry)
    caplog.clear()
    hass.states.async_set("sensor.zonneplan_price", "unavailable")
    await cyc(hass, c, 5)
    logs = [r.getMessage() for r in caplog.records if "chargeplan" in r.name and r.levelname in ("INFO", "WARNING", "ERROR")]
    print("OUT", logs)
    assert len(logs) == 1

async def test_S4_second_car_not_blocked(hass, freezer):
    freezer.move_to(T0)
    entry = await slow_entry(hass)
    c = await setup(hass, entry); await cyc(hass, c)
    hass.states.async_set("device_tracker.car_a", "not_home")
    hass.states.async_set("binary_sensor.car_a_plugged", "off")
    for _ in range(3):
        freezer.tick(timedelta(minutes=10)); await cyc(hass, c)
    print("OUT", get_claim(hass, "switch.slow"))
    assert not get_claim(hass, "switch.slow").claims

async def test_S5_calendar_ok_after_all_day_deadline(hass, freezer):
    now = datetime(2026, 6, 2, 5, 58, tzinfo=UTC); freezer.move_to(now)
    entry, cnt = await make(hass, [{"summary": "Car A 80%", "start": "2026-06-02", "end": "2026-06-03"}], now=now, prices=[0.3] * 30)
    c = await setup(hass, entry)
    freezer.tick(timedelta(minutes=10)); cnt["n"] = 0
    for _ in range(20):
        freezer.tick(timedelta(seconds=10)); await cyc(hass, c)
    print("OUT", cnt["n"]); assert cnt["n"] <= 2

def test_S6_optional_entity_fields_use_picker():
    from custom_components.chargeplan import config_flow as cf
    bad = []
    for s in (cf.ev_schema, cf.charger_schema, cf.solar_schema, cf.precondition_schema):
        for f in probatio.to_field_list(s(), custom_serializer=cv.custom_serializer):
            if f["name"] in cf.OPTIONAL_ENTITY_FIELDS and "selector" not in f:
                bad.append(f["name"])
    print("OUT", bad); assert not bad

async def test_S7_optional_entity_clear_by_omission(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], {"precondition_entity": "climate.gone"}, prices=CHEAP)
    await setup(hass, entry)
    r = await opt(hass, entry, "preconditioning", {"precondition_lead_minutes": 20, "precondition_hvac_mode": "turn_on"})
    assert r["type"] == "create_entry" and not entry.options.get("precondition_entity")

async def test_S8_wrong_domain_rejected(hass, freezer):
    from homeassistant.data_entry_flow import InvalidData
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP); await setup(hass, entry)
    try:
        r = await opt(hass, entry, "preconditioning", {"precondition_entity": "sensor.car_a_soc", "precondition_lead_minutes": 20, "precondition_hvac_mode": "turn_on"})
    except InvalidData as e:
        print("OUT InvalidData", e.schema_errors); return
    print("OUT", r["type"], r["errors"]); assert r["errors"]

async def test_S9_failed_options_form_keeps_input(hass, freezer):
    freezer.move_to(T0)
    entry, _ = await make(hass, [], prices=CHEAP); await setup(hass, entry)
    r = await opt(hass, entry, "prices", {"price_sensor": "sensor.zonneplan_price", "price_adapter": "generic", "negative_price_cap_soc": 55, "failsafe_safety_window_hours": 6, "boost_target_soc": "abc"})
    d = {str(k): (k.default() if callable(getattr(k, "default", None)) else None) for k in r["data_schema"].schema}
    print("OUT", r["errors"], d["price_adapter"], d["negative_price_cap_soc"])
    assert d["negative_price_cap_soc"] == 55
