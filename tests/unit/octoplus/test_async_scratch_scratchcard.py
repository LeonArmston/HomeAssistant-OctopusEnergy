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
async def test_scratch_returns_result_and_forces_refresh(refresh_error, caplog):
  data = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": None,
  })
  hass, coordinator, client, sensor = create_sensor(data)
  scratchcard = {"status": "WON", "offer": {"slug": "coffee"}}
  client.async_scratch_scratchcard.return_value = scratchcard
  coordinator.async_refresh.side_effect = refresh_error

  result = await sensor.async_scratch_scratchcard()

  assert result == {"scratchcard": scratchcard}
  client.async_scratch_scratchcard.assert_awaited_once_with(ACCOUNT_ID, "session-reference")
  coordinator.async_refresh.assert_awaited_once()
  assert hass.data[DOMAIN][ACCOUNT_ID][DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE] is True
  if refresh_error is not None:
    assert "Failed to refresh scratchcard data" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("data,translation_key", [
  (None, "octoplus_scratchcard_no_active_session"),
  (OctoplusScratchcardResponse(activeSession=None, scratchcard=None), "octoplus_scratchcard_no_active_session"),
  (OctoplusScratchcardResponse.model_validate({"activeSession": {}, "scratchcard": None}), "octoplus_scratchcard_no_session_reference"),
  (OctoplusScratchcardResponse.model_validate({"activeSession": {"externalReference": ""}, "scratchcard": None}), "octoplus_scratchcard_no_session_reference"),
  (OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": {"status": "DID_NOT_WIN"},
  }), "octoplus_scratchcard_already_scratched"),
])
async def test_scratch_requires_unscratched_session_with_reference(data, translation_key):
  hass, coordinator, client, sensor = create_sensor(data)
  with pytest.raises(ServiceValidationError) as error:
    await sensor.async_scratch_scratchcard()

  assert error.value.translation_domain == DOMAIN
  assert error.value.translation_key == translation_key
  client.async_scratch_scratchcard.assert_not_awaited()
  coordinator.async_refresh.assert_not_awaited()
  assert DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE not in hass.data[DOMAIN][ACCOUNT_ID]


@pytest.mark.asyncio
async def test_scratch_api_error_is_raised_without_refreshing():
  data = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": None,
  })
  hass, coordinator, client, sensor = create_sensor(data)
  client.async_scratch_scratchcard.side_effect = RequestException("unavailable", [])

  with pytest.raises(RequestException):
    await sensor.async_scratch_scratchcard()

  coordinator.async_refresh.assert_not_awaited()
  assert DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE not in hass.data[DOMAIN][ACCOUNT_ID]
