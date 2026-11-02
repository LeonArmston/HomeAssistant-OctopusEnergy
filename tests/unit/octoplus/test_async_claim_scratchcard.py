from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.octopus_energy.api_client import OctopusEnergyApiClient, RequestException
from custom_components.octopus_energy.api_client.scratchcard import OctoplusScratchcardResponse
from custom_components.octopus_energy.const import DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE, DOMAIN
from custom_components.octopus_energy.octoplus.scratchcard_available import OctopusEnergyOctoplusScratchcardAvailable


ACCOUNT_ID = "A-12345678"


def create_sensor(data):
  hass = HomeAssistant("/tmp")
  hass.data[DOMAIN] = {ACCOUNT_ID: {}}
  coordinator = Mock(data=SimpleNamespace(data=data), async_refresh=AsyncMock())
  client = Mock(spec=OctopusEnergyApiClient)
  sensor = OctopusEnergyOctoplusScratchcardAvailable(hass, coordinator, client, ACCOUNT_ID)
  return hass, coordinator, client, sensor


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh_error", [None, UpdateFailed("refresh unavailable")])
async def test_claim_returns_reward_id_and_forces_refresh(refresh_error, caplog):
  data = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": {"offer": {"slug": "coffee"}},
  })
  hass, coordinator, client, sensor = create_sensor(data)
  client.async_claim_scratchcard.return_value = "reward-123"
  coordinator.async_refresh.side_effect = refresh_error

  result = await sensor.async_claim_scratchcard()

  assert result == {"reward_id": "reward-123"}
  client.async_claim_scratchcard.assert_awaited_once_with(ACCOUNT_ID, "coffee")
  coordinator.async_refresh.assert_awaited_once()
  assert hass.data[DOMAIN][ACCOUNT_ID][DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE] is True
  if refresh_error is not None:
    assert "Failed to refresh scratchcard data" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("data,translation_key", [
  (None, "octoplus_scratchcard_no_card_to_claim"),
  (OctoplusScratchcardResponse(activeSession=None, scratchcard=None), "octoplus_scratchcard_no_card_to_claim"),
  (OctoplusScratchcardResponse.model_validate({"scratchcard": {"offer": None}}), "octoplus_scratchcard_no_offer_slug"),
  (OctoplusScratchcardResponse.model_validate({"scratchcard": {"offer": {}}}), "octoplus_scratchcard_no_offer_slug"),
  (OctoplusScratchcardResponse.model_validate({"scratchcard": {"offer": {"slug": ""}}}), "octoplus_scratchcard_no_offer_slug"),
])
async def test_claim_requires_scratched_card_with_offer_slug(data, translation_key):
  hass, coordinator, client, sensor = create_sensor(data)
  with pytest.raises(ServiceValidationError) as error:
    await sensor.async_claim_scratchcard()

  assert error.value.translation_domain == DOMAIN
  assert error.value.translation_key == translation_key
  client.async_claim_scratchcard.assert_not_awaited()
  coordinator.async_refresh.assert_not_awaited()
  assert DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE not in hass.data[DOMAIN][ACCOUNT_ID]


@pytest.mark.asyncio
async def test_claim_api_error_is_raised_without_refreshing():
  data = OctoplusScratchcardResponse.model_validate({"scratchcard": {"offer": {"slug": "coffee"}}})
  hass, coordinator, client, sensor = create_sensor(data)
  client.async_claim_scratchcard.side_effect = RequestException("unavailable", [])

  with pytest.raises(RequestException):
    await sensor.async_claim_scratchcard()

  coordinator.async_refresh.assert_not_awaited()
  assert DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE not in hass.data[DOMAIN][ACCOUNT_ID]
