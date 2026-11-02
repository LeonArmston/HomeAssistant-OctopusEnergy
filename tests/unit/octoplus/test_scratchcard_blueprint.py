from pathlib import Path

import pytest
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, PLATFORM_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.script import Script
from homeassistant.util.yaml import load_yaml_dict

from custom_components.octopus_energy.const import DOMAIN


SENSOR = "binary_sensor.octopus_energy_a_12345678_octoplus_scratchcard_available"
WIN = {"status": "WON", "offer": {"slug": "coffee", "featureDisplayText": "A free coffee"}}


def load_blueprint(auto_claim):
  path = Path(__file__).resolve().parents[3].joinpath(
    "_docs", "blueprints", "octopus_energy_scratch_monday_scratchcard.yaml"
  )
  blueprint = Blueprint(load_yaml_dict(path), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA)
  input_values: dict[str, str | bool] = {"scratchcard_sensor": SENSOR}
  if auto_claim is not None:
    input_values["auto_claim"] = auto_claim
  inputs = BlueprintInputs(blueprint, {
    "alias": "Scratchcard test",
    "id": "scratchcard_test",
    "use_blueprint": {
      "path": str(path),
      "input": input_values,
    },
  })
  inputs.validate()
  return PLATFORM_SCHEMA(inputs.async_substitute())


@pytest.mark.asyncio
@pytest.mark.parametrize("scratchcard,auto_claim,claim_response,claim_error,expect_claim,expected_message", [
  (WIN, True, "reward-123", False, True, "You won and claimed: A free coffee"),
  (WIN, None, "reward-123", False, True, "You won and claimed: A free coffee"),
  (WIN, False, None, False, False, "You won: A free coffee"),
  ({"status": "DID_NOT_WIN", "offer": None}, True, None, False, False, "No prize was reported"),
  (None, True, None, False, False, "returned no result"),
  ({"status": "WON", "offer": {"featureDisplayText": "A free coffee"}}, True, None, False, False, "could not be confirmed"),
  (WIN, True, None, True, True, "could not be confirmed"),
  (WIN, True, None, False, True, "could not be confirmed"),
])
async def test_blueprint_notifications_match_scratch_and_claim_outcomes(
    scratchcard, auto_claim, claim_response, claim_error, expect_claim, expected_message
):
  hass = HomeAssistant("/tmp")
  calls = []
  notifications = []

  async def scratch(call):
    calls.append("scratch")
    return {SENSOR: {"scratchcard": scratchcard}}

  async def claim(call):
    calls.append("claim")
    if claim_error:
      raise HomeAssistantError("Claim failed")
    return {SENSOR: {"reward_id": claim_response}}

  async def notify(call):
    notifications.append(call.data["message"])

  hass.services.async_register(DOMAIN, "scratch_scratchcard", scratch, supports_response=SupportsResponse.OPTIONAL)
  hass.services.async_register(DOMAIN, "claim_scratchcard", claim, supports_response=SupportsResponse.OPTIONAL)
  hass.services.async_register("persistent_notification", "create", notify)
  automation = load_blueprint(auto_claim)
  assert automation["triggers"][0]["entity_id"] == SENSOR
  assert automation["triggers"][0]["to"] == "on"
  script = Script(hass, automation["actions"], "scratchcard_test", "automation")

  await script.async_run(
    run_variables={"claim_result": {SENSOR: {"reward_id": "stale-reward"}}},
    context=Context(),
  )

  assert calls == (["scratch", "claim"] if expect_claim else ["scratch"])
  assert len(notifications) == 1
  assert expected_message in notifications[0]
