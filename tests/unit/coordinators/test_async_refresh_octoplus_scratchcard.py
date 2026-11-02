from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util.dt import now

from custom_components.octopus_energy.api_client import OctopusEnergyApiClient, RequestException
from custom_components.octopus_energy.api_client.scratchcard import OctoplusScratchcardResponse
from custom_components.octopus_energy.const import DATA_CLIENT, DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE, DOMAIN
from custom_components.octopus_energy.coordinators.octoplus_scratchcard import (
  OctoplusScratchcardCoordinatorResult,
  async_refresh_octoplus_scratchcard,
  async_setup_octoplus_scratchcard_coordinator,
)
from custom_components.octopus_energy.octoplus.scratchcard_available import OctopusEnergyOctoplusScratchcardAvailable


@pytest.mark.asyncio
async def test_refresh_returns_data_and_waits_until_next_refresh():
  current = now()
  data = OctoplusScratchcardResponse.model_validate({
    "activeSession": {},
    "scratchcard": None,
  })
  client = AsyncMock()
  client.async_get_octoplus_scratchcard.return_value = data

  result = await async_refresh_octoplus_scratchcard(current, client, "A-12345678", None)
  assert result.data is data
  assert result.request_attempts == 1
  assert result.next_refresh > current
  client.async_get_octoplus_scratchcard.assert_awaited_once_with("A-12345678")

  cached_result = await async_refresh_octoplus_scratchcard(current, client, "A-12345678", result)
  assert cached_result is result
  assert client.async_get_octoplus_scratchcard.await_count == 1

  new_data = OctoplusScratchcardResponse.model_validate({
    "activeSession": None,
    "scratchcard": None,
  })
  client.async_get_octoplus_scratchcard.return_value = new_data
  refreshed_result = await async_refresh_octoplus_scratchcard(result.next_refresh, client, "A-12345678", result)
  assert refreshed_result.data is new_data
  assert client.async_get_octoplus_scratchcard.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("has_cached_data", [True, False])
async def test_api_failure_preserves_cached_data_and_schedules_retry(has_cached_data):
  current = now()
  data = OctoplusScratchcardResponse.model_validate({
    "activeSession": {},
    "scratchcard": None,
  })
  existing = OctoplusScratchcardCoordinatorResult(current, 1, data) if has_cached_data else None
  error = RequestException("Unavailable", [])
  client = AsyncMock()
  client.async_get_octoplus_scratchcard.side_effect = error
  refresh_time = existing.next_refresh if existing is not None else current

  result = await async_refresh_octoplus_scratchcard(refresh_time, client, "A-12345678", existing)
  assert result.data is (data if has_cached_data else None)
  assert result.request_attempts == 2
  assert result.last_error is error
  assert result.next_refresh > refresh_time

  client.async_get_octoplus_scratchcard.side_effect = None
  client.async_get_octoplus_scratchcard.return_value = data
  recovered = await async_refresh_octoplus_scratchcard(result.next_refresh, client, "A-12345678", result)
  assert recovered.data is data
  assert recovered.request_attempts == 1
  assert recovered.last_error is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [True, False])
async def test_forced_refresh_fetches_before_cache_expires(fails):
  current = now()
  cached = OctoplusScratchcardResponse.model_validate({"activeSession": {}, "scratchcard": None})
  updated = OctoplusScratchcardResponse.model_validate({"activeSession": {}, "scratchcard": {"status": "WON"}})
  existing = OctoplusScratchcardCoordinatorResult(current, 1, cached)
  client = AsyncMock()
  error = RequestException("Unavailable", [])
  if fails:
    client.async_get_octoplus_scratchcard.side_effect = error
  else:
    client.async_get_octoplus_scratchcard.return_value = updated

  result = await async_refresh_octoplus_scratchcard(current, client, "A-12345678", existing, force_update=True)

  client.async_get_octoplus_scratchcard.assert_awaited_once_with("A-12345678")
  assert result.data is (cached if fails else updated)
  assert result.last_error is (error if fails else None)


@pytest.mark.asyncio
async def test_scratch_then_claim_refreshes_real_coordinator_each_time():
  account_id = "A-12345678"
  available = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": None,
  })
  scratched = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": {"status": "WON", "offer": {"slug": "coffee"}},
  })
  claimed = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": {"status": "PRIZE_CLAIMED", "offer": {"slug": "coffee"}},
  })
  client = Mock(spec=OctopusEnergyApiClient)
  client.async_get_octoplus_scratchcard.side_effect = [available, scratched, claimed]
  client.async_scratch_scratchcard.return_value = {"status": "WON", "offer": {"slug": "coffee"}}
  client.async_claim_scratchcard.return_value = "reward-123"
  hass = HomeAssistant("/tmp")
  hass.data[DOMAIN] = {account_id: {DATA_CLIENT: client}}
  with patch("homeassistant.helpers.frame.report_usage"):
    coordinator = await async_setup_octoplus_scratchcard_coordinator(hass, account_id)
  await coordinator.async_refresh()
  sensor = OctopusEnergyOctoplusScratchcardAvailable(hass, coordinator, client, account_id)

  assert sensor.is_on is True
  assert await sensor.async_scratch_scratchcard() == {
    "scratchcard": {"status": "WON", "offer": {"slug": "coffee"}},
  }
  assert coordinator.data.data is scratched
  assert sensor.is_on is False
  assert await sensor.async_claim_scratchcard() == {"reward_id": "reward-123"}
  assert coordinator.data.data is claimed
  assert sensor.extra_state_attributes["scratchcard_status"] == "PRIZE_CLAIMED"
  assert client.async_get_octoplus_scratchcard.await_count == 3
  assert DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE not in hass.data[DOMAIN][account_id]


@pytest.mark.asyncio
async def test_failed_refresh_after_scratch_preserves_result_and_cached_data(caplog):
  account_id = "A-12345678"
  available = OctoplusScratchcardResponse.model_validate({
    "activeSession": {"externalReference": "session-reference"},
    "scratchcard": None,
  })
  error = RequestException("Refresh unavailable", [])
  client = Mock(spec=OctopusEnergyApiClient)
  client.async_get_octoplus_scratchcard.side_effect = [available, error]
  client.async_scratch_scratchcard.return_value = {"status": "WON", "offer": {"slug": "coffee"}}
  hass = HomeAssistant("/tmp")
  hass.data[DOMAIN] = {account_id: {DATA_CLIENT: client}}
  with patch("homeassistant.helpers.frame.report_usage"):
    coordinator = await async_setup_octoplus_scratchcard_coordinator(hass, account_id)
  await coordinator.async_refresh()
  sensor = OctopusEnergyOctoplusScratchcardAvailable(hass, coordinator, client, account_id)

  assert await sensor.async_scratch_scratchcard() == {
    "scratchcard": {"status": "WON", "offer": {"slug": "coffee"}},
  }
  assert coordinator.data.data is available
  assert coordinator.data.last_error is error
  assert "using cached data" in caplog.text
