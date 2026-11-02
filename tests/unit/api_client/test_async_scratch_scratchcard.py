import json
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.octopus_energy.api_client import (
  OctopusEnergyApiClient,
  RequestException,
  TimeoutException,
  backend_scratch_scratchcard_mutation,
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
async def test_scratch_returns_result_and_sends_expected_variables():
  scratchcard = {
    "externalReference": "card-reference",
    "status": "WON",
    "offer": {"slug": "coffee", "featureDisplayText": "A free coffee"},
    "prize": {"__typename": "OctoplusOfferType"},
  }
  session = create_session({"data": {"scratchOctoplusScratchcard": {"scratchcard": scratchcard}}})
  client = OctopusEnergyApiClient("test-api-key")
  client._graphql_token = "test-token"

  with patch.object(client, "async_refresh_token", AsyncMock()) as refresh_token:
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      result = await client.async_scratch_scratchcard("A-12345678", "session-reference")

  assert result == scratchcard
  refresh_token.assert_awaited_once()
  assert "scratchOctoplusScratchcard(input: $input)" in backend_scratch_scratchcard_mutation
  assert "scratchcardSessionExternalReference" in session.post.call_args.kwargs["json"]["variables"]["input"]
  assert "__typename" in backend_scratch_scratchcard_mutation
  session.post.assert_called_once_with(
    "https://api.backend.octopus.energy/v1/graphql/",
    json={
      "query": backend_scratch_scratchcard_mutation,
      "variables": {"input": {
        "accountNumber": "A-12345678",
        "scratchcardSessionExternalReference": "session-reference",
      }},
    },
    headers={"Authorization": "test-token", integration_context_header: "scratch-scratchcard"},
  )


@pytest.mark.asyncio
async def test_no_scratchcard_returns_none_and_logs_warning(caplog):
  session = create_session({"data": {"scratchOctoplusScratchcard": {"scratchcard": None}}})
  client = OctopusEnergyApiClient("test-api-key")
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      assert await client.async_scratch_scratchcard("A-12345678", "session-reference") is None

  assert "returned no scratchcard result" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
  None,
  {},
  {"data": None},
  {"data": {}},
  {"data": {"scratchOctoplusScratchcard": None}},
  {"data": {"scratchOctoplusScratchcard": {"scratchcard": []}}},
])
async def test_invalid_scratch_response_raises(body):
  client = OctopusEnergyApiClient("test-api-key")
  session = create_session({})
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      with patch.object(client, "__async_read_response__", AsyncMock(return_value=body)):
        with pytest.raises(RequestException):
          await client.async_scratch_scratchcard("A-12345678", "session-reference")


@pytest.mark.asyncio
async def test_scratch_graphql_errors_are_raised():
  session = create_session({"errors": [{"message": "Scratchcard unavailable"}]})
  client = OctopusEnergyApiClient("test-api-key")
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(return_value=session)):
      with pytest.raises(RequestException):
        await client.async_scratch_scratchcard("A-12345678", "session-reference")


@pytest.mark.asyncio
async def test_scratch_timeout_is_translated():
  client = OctopusEnergyApiClient("test-api-key")
  with patch.object(client, "async_refresh_token", AsyncMock()):
    with patch.object(client, "_create_client_session", AsyncMock(side_effect=TimeoutError)):
      with pytest.raises(TimeoutException):
        await client.async_scratch_scratchcard("A-12345678", "session-reference")
