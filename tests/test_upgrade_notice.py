"""Tests for the one-time delayed top-off upgrade notice."""

from __future__ import annotations

from custom_components.chargeplan.const import (
    CONF_LAST_NOTIFIED_FEATURE,
    DOMAIN,
    FEATURE_DELAYED_TOP_OFF,
)
from custom_components.chargeplan.repairs import async_create_fix_flow
from custom_components.chargeplan.upgrade_notice import issue_id_for_entry
from homeassistant.components.repairs import DOMAIN as REPAIRS_DOMAIN
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.conftest import BASE_CONFIG, async_setup_base_entities, register_core_services
from tests.test_config_flow import _complete_flow


async def test_upgrade_creates_one_time_repair_issue(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id_for_entry(entry.entry_id))
    assert issue is not None
    assert issue.translation_key == "delayed_top_off_available"
    assert issue.is_persistent is True
    assert entry.minor_version == 2
    assert entry.data[CONF_LAST_NOTIFIED_FEATURE] == FEATURE_DELAYED_TOP_OFF

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    issues = [
        item
        for item in ir.async_get(hass).issues.values()
        if item.issue_id == issue_id_for_entry(entry.entry_id)
    ]
    assert len(issues) == 1


async def test_dismissed_upgrade_notice_does_not_return(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    issue_id = issue_id_for_entry(entry.entry_id)
    ir.async_ignore_issue(hass, DOMAIN, issue_id, True)
    ir.async_delete_issue(hass, DOMAIN, issue_id)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_new_install_does_not_show_upgrade_notice(hass: HomeAssistant) -> None:
    register_core_services(hass)
    await async_setup_base_entities(hass)
    result = await _complete_flow(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert result["data"][CONF_LAST_NOTIFIED_FEATURE] == FEATURE_DELAYED_TOP_OFF
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id_for_entry(entry.entry_id)) is None


async def test_removing_entry_deletes_upgrade_notice(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    issue_id = issue_id_for_entry(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_repair_flow_can_enable_delayed_top_off(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    issue_id = issue_id_for_entry(entry.entry_id)
    flow = await async_create_fix_flow(hass, issue_id, {"entry_id": entry.entry_id})
    flow.hass = hass
    flow.data = {"entry_id": entry.entry_id}
    # Home Assistant starts a repair flow with {"issue_id": ...} as the first input.
    result = await flow.async_step_init({"issue_id": issue_id})
    assert result["type"] == "form"
    assert result["step_id"] == "confirm"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    assert "issue_id" not in entry.options
    result = await flow.async_step_confirm(
        {"enable_delayed_top_off": True, "top_off_hold_soc": 85}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    assert coordinator.settings.delayed_top_off_enabled is True
    assert entry.options["top_off_hold_soc"] == 85
    assert "issue_id" not in entry.options
    assert "enable_delayed_top_off" not in entry.options


async def test_repair_flow_manager_shows_form_until_submit(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    issue_id = issue_id_for_entry(entry.entry_id)
    manager = repairs_flow_manager(hass)
    assert manager is not None
    result = await manager.async_init(DOMAIN, data={"issue_id": issue_id})
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "confirm"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    assert entry.options.get("issue_id") is None
    assert hass.states.get("switch.car_a_delayed_top_off_enabled").state == "off"

    result = await manager.async_configure(
        result["flow_id"],
        {"enable_delayed_top_off": True, "top_off_hold_soc": 82},
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert "issue_id" not in entry.options
    assert entry.options["top_off_hold_soc"] == 82
    coordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    assert coordinator.settings.delayed_top_off_enabled is True
