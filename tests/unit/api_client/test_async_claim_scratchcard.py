import json
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.octopus_energy.api_client import (
  OctopusEnergyApiClient,
  RequestException,
  TimeoutException,
  backend_claim_scratchcard_mutation,
  integration_context_header,
)


def create_session(body):
  response = Mock(status=200)
  response.request_info.headers = {}
  response.text = AsyncMock(return_value=json.dumps(body))
  session = Mock()
  session.post.return_value.__aenter__ = AsyncMock(return_value=response)
  session.post.return_value.__aexit__ = AsyncMock(return_value=False)
  return session


@pytest.mark.asyncio
async def test_claim_returns_reward_id_and_sends_expected_variables():
  session = create_session({"data": {"claimOctoplusReward": {"rewardId": "reward-123"}}})
  client = OctopusEnergyApiClient("test-api-key")
  client._graphql_token = "test-token"

  with patch.object(client, "async_refresh_token", AsyncMock()) as refresh_token:
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      result = await client.async_claim_scratchcard("A-12345678", "coffee")

  assert result == "reward-123"
  refresh_token.assert_awaited_once()
  assert "claimOctoplusReward(accountNumber: $accountNumber, offerSlug: $offerSlug)" in backend_claim_scratchcard_mutation
  assert "rewardId" in backend_claim_scratchcard_mutation
  session.post.assert_called_once_with(
    "https://api.backend.octopus.energy/v1/graphql/",
    json={
      "query": backend_claim_scratchcard_mutation,
      "variables": {"accountNumber": "A-12345678", "offerSlug": "coffee"},
    },
    headers={"Authorization": "test-token", integration_context_header: "claim-scratchcard"},
  )


@pytest.mark.asyncio
@pytest.mark.parametrize("reward", [{}, {"rewardId": None}])
async def test_missing_reward_id_returns_none_and_logs_warning(reward, caplog):
  session = create_session({"data": {"claimOctoplusReward": reward}})
  client = OctopusEnergyApiClient("test-api-key")
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      assert await client.async_claim_scratchcard("A-12345678", "coffee") is None

  assert "returned no reward ID" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
  None,
  {},
  {"data": None},
  {"data": {}},
  {"data": {"claimOctoplusReward": None}},
  {"data": {"claimOctoplusReward": {"rewardId": 123}}},
])
async def test_invalid_claim_response_raises(body):
  client = OctopusEnergyApiClient("test-api-key")
  session = create_session({})
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      with patch.object(client, "__async_read_response__", AsyncMock(return_value=body)):
        with pytest.raises(RequestException):
          await client.async_claim_scratchcard("A-12345678", "coffee")


@pytest.mark.asyncio
async def test_claim_graphql_errors_are_raised():
  session = create_session({"errors": [{"message": "Reward unavailable"}]})
  client = OctopusEnergyApiClient("test-api-key")
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      with pytest.raises(RequestException):
        await client.async_claim_scratchcard("A-12345678", "coffee")


@pytest.mark.asyncio
async def test_claim_timeout_is_translated():
  client = OctopusEnergyApiClient("test-api-key")
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(side_effect=TimeoutError)):
      with pytest.raises(TimeoutException):
        await client.async_claim_scratchcard("A-12345678", "coffee")
