import logging
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import EntityPlatform

from custom_components.octopus_energy.api_client import OctopusEnergyApiClient
from custom_components.octopus_energy.api_client.scratchcard import OctoplusScratchcardResponse
from custom_components.octopus_energy.binary_sensor import async_setup_entry
from custom_components.octopus_energy.const import CONFIG_ACCOUNT_ID, CONFIG_KIND, CONFIG_KIND_ACCOUNT, DATA_ACCOUNT, DATA_CLIENT, DOMAIN


def create_client(account_id):
  client = Mock(spec=OctopusEnergyApiClient)
  client.async_get_octoplus_scratchcard.side_effect = [
    OctoplusScratchcardResponse.model_validate({
      "activeSession": {"externalReference": f"session-{account_id}"},
      "scratchcard": None,
    }),
    OctoplusScratchcardResponse.model_validate({
      "activeSession": {"externalReference": f"session-{account_id}"},
      "scratchcard": {"status": "WON", "offer": {"slug": f"offer-{account_id}"}},
    }),
    OctoplusScratchcardResponse.model_validate({
      "activeSession": {"externalReference": f"session-{account_id}"},
      "scratchcard": {"status": "PRIZE_CLAIMED", "offer": {"slug": f"offer-{account_id}"}},
    }),
  ]
  client.async_scratch_scratchcard.return_value = {"status": "WON", "offer": {"slug": f"offer-{account_id}"}}
  client.async_claim_scratchcard.return_value = f"reward-{account_id}"
  return client


async def setup_accounts(account_ids):
  hass = HomeAssistant("/tmp")
  hass.data[DOMAIN] = {}
  platform = EntityPlatform(
    hass=hass,
    logger=logging.getLogger(__name__),
    domain="binary_sensor",
    platform_name=DOMAIN,
    platform=None,
    scan_interval=timedelta(seconds=30),
    entity_namespace=None,
  )
  clients = {}
  sensors = {}

  def add_entities(entities):
    for entity in entities:
      entity.hass = hass
      platform.entities[entity.entity_id] = entity
      platform.domain_platform_entities[entity.entity_id] = entity
      sensors[entity._account_id] = entity

  with patch("homeassistant.helpers.frame.report_usage"):
    with patch("custom_components.octopus_energy.binary_sensor.entity_platform.async_get_current_platform", return_value=platform):
      with patch("custom_components.octopus_energy.binary_sensor.async_get_account_debug_override", AsyncMock(return_value=None)):
        for account_id in account_ids:
          client = clients[account_id] = create_client(account_id)
          hass.data[DOMAIN][account_id] = {
            DATA_CLIENT: client,
            DATA_ACCOUNT: SimpleNamespace(account={"electricity_meter_points": [], "octoplus_enrolled": True}),
          }
          entry = SimpleNamespace(data={CONFIG_KIND: CONFIG_KIND_ACCOUNT, CONFIG_ACCOUNT_ID: account_id})
          await async_setup_entry(hass, entry, add_entities)

  return hass, platform, clients, sensors


@pytest.mark.asyncio
@pytest.mark.parametrize("return_response", [True, False])
async def test_registered_services_route_to_each_account_and_return_entity_keyed_results(return_response):
  account_ids = ["A-12345678", "A-87654321"]
  hass, _, clients, sensors = await setup_accounts(account_ids)
  entity_ids = [sensors[account_id].entity_id for account_id in account_ids]

  scratch_result = await hass.services.async_call(
    DOMAIN, "scratch_scratchcard", {"entity_id": entity_ids}, blocking=True, return_response=return_response
  )
  if return_response:
    assert scratch_result == {
      sensors[account_id].entity_id: {"scratchcard": {"status": "WON", "offer": {"slug": f"offer-{account_id}"}}}
      for account_id in account_ids
    }
  else:
    assert scratch_result is None

  claim_result = await hass.services.async_call(
    DOMAIN, "claim_scratchcard", {"entity_id": entity_ids}, blocking=True, return_response=True
  )
  assert claim_result == {
    sensors[account_id].entity_id: {"reward_id": f"reward-{account_id}"}
    for account_id in account_ids
  }
  for account_id in account_ids:
    clients[account_id].async_scratch_scratchcard.assert_awaited_once_with(account_id, f"session-{account_id}")
    clients[account_id].async_claim_scratchcard.assert_awaited_once_with(account_id, f"offer-{account_id}")
    assert clients[account_id].async_get_octoplus_scratchcard.await_count == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("service_name", ["scratch_scratchcard", "claim_scratchcard"])
async def test_targeting_another_binary_sensor_gives_a_useful_validation_error(service_name):
  account_id = "A-12345678"
  hass, platform, _, _ = await setup_accounts([account_id])
  other = BinarySensorEntity()
  other.entity_id = "binary_sensor.other_octopus_sensor"
  other._account_id = account_id
  other.hass = hass
  platform.domain_platform_entities[other.entity_id] = other

  with pytest.raises(ServiceValidationError) as error:
    await hass.services.async_call(
      DOMAIN, service_name, {"entity_id": other.entity_id}, blocking=True, return_response=True
    )
  assert error.value.translation_placeholders == {
    "entity_id": other.entity_id,
    "service": f"{DOMAIN}.{service_name}",
    "expected_entity_id": "binary_sensor.octopus_energy_a_12345678_octoplus_scratchcard_available",
  }
