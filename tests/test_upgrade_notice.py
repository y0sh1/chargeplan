"""Tests for the one-time delayed top-off upgrade notice."""

from __future__ import annotations

from custom_components.chargeplan.const import (
    CONF_LAST_NOTIFIED_FEATURE,
    DOMAIN,
    FEATURE_DELAYED_TOP_OFF,
)
from custom_components.chargeplan.repairs import async_create_fix_flow
from custom_components.chargeplan.upgrade_notice import issue_id_for_entry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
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


async def test_repair_flow_can_enable_delayed_top_off(hass: HomeAssistant) -> None:
    register_core_services(hass, events=[])
    await async_setup_base_entities(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Car A", data=BASE_CONFIG, minor_version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    flow = await async_create_fix_flow(
        hass, issue_id_for_entry(entry.entry_id), {"entry_id": entry.entry_id}
    )
    flow.hass = hass
    result = await flow.async_step_init()
    assert result["type"] == "form"
    result = await flow.async_step_init(
        {"enable_delayed_top_off": True, "top_off_hold_soc": 85}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    assert coordinator.settings.delayed_top_off_enabled is True
    assert entry.options["top_off_hold_soc"] == 85
