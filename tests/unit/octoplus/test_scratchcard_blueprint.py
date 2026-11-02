from pathlib import Path
from typing import Any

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


def load_blueprint(auto_claim, **extra_inputs):
  path = Path(__file__).resolve().parents[3].joinpath(
    "_docs", "blueprints", "octopus_energy_scratch_monday_scratchcard.yaml"
  )
  blueprint = Blueprint(load_yaml_dict(path), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA)
  input_values: dict[str, Any] = {"scratchcard_sensor": SENSOR, **extra_inputs}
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
@pytest.mark.parametrize("send_notification", [None, True, False])
@pytest.mark.parametrize("custom_actions", [False, True])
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
    scratchcard, auto_claim, claim_response, claim_error, expect_claim, expected_message,
    send_notification, custom_actions
):
  hass = HomeAssistant("/tmp")
  hass.states.async_set(SENSOR, "on")
  calls = []
  notifications = []
  custom_notifications = []

  async def scratch(call):
    calls.append("scratch")
    return {SENSOR: {"scratchcard": scratchcard}}

  async def claim(call):
    calls.append("claim")
    if claim_error:
      raise HomeAssistantError("Claim failed")
    return {SENSOR: {"reward_id": claim_response}}

  async def notify(call):
    calls.append("notification")
    notifications.append(call.data["message"])

  async def before(call):
    calls.append("before")
    assert call.data["message"] == f"Starting {SENSOR}"

  async def custom_notify(call):
    calls.append("after")
    custom_notifications.append(call.data)

  async def trigger_automation(call):
    calls.append("automation")
    assert call.data["entity_id"] == ["automation.scratchcard_result"]

  hass.services.async_register(DOMAIN, "scratch_scratchcard", scratch, supports_response=SupportsResponse.OPTIONAL)
  hass.services.async_register(DOMAIN, "claim_scratchcard", claim, supports_response=SupportsResponse.OPTIONAL)
  hass.services.async_register("persistent_notification", "create", notify)
  hass.services.async_register("test", "before", before)
  hass.services.async_register("notify", "mobile_app_test", custom_notify)
  hass.services.async_register("automation", "trigger", trigger_automation)
  extra_inputs = {}
  if send_notification is not None:
    extra_inputs["send_notification"] = send_notification
  if custom_actions:
    extra_inputs["pre_actions"] = [{
      "action": "test.before",
      "data": {"message": "Starting {{ sensor_entity }}"},
    }]
    extra_inputs["actions"] = [
      {
        "variables": {"custom_title": "Scratchcard result"},
      },
      {
        "action": "notify.mobile_app_test",
        "data": {
          "title": "{{ custom_title }}",
          "message": "{{ message }}",
          "data": {
            "scratched": "{{ scratched }}",
            "won": "{{ won }}",
            "claimed": "{{ claimed }}",
            "prize": "{{ prize_text }}",
            "sensor": "{{ sensor_entity }}",
          },
        },
      },
      {
        "action": "automation.trigger",
        "target": {"entity_id": "automation.scratchcard_result"},
      },
    ]
  automation = load_blueprint(auto_claim, **extra_inputs)
  assert automation["triggers"][0]["entity_id"] == SENSOR
  assert automation["triggers"][0]["to"] == "on"
  script = Script(hass, automation["actions"], "scratchcard_test", "automation")

  await script.async_run(
    run_variables={"claim_result": {SENSOR: {"reward_id": "stale-reward"}}},
    context=Context(),
  )

  expected_calls = ["before"] if custom_actions else []
  expected_calls += ["scratch", "claim"] if expect_claim else ["scratch"]
  if send_notification is not False:
    expected_calls.append("notification")
  if custom_actions:
    expected_calls += ["after", "automation"]
  assert calls == expected_calls
  assert len(notifications) == (0 if send_notification is False else 1)
  if notifications:
    assert expected_message in notifications[0]
  assert len(custom_notifications) == (1 if custom_actions else 0)
  if custom_notifications:
    notification = custom_notifications[0]
    assert notification["title"] == "Scratchcard result"
    assert expected_message in notification["message"]
    if notifications:
      assert notification["message"] == notifications[0]
    assert notification["data"] == {
      "scratched": scratchcard is not None,
      "won": scratchcard is not None and isinstance(scratchcard.get("offer"), dict),
      "claimed": expect_claim and not claim_error and claim_response is not None,
      "prize": "A free coffee" if scratchcard and scratchcard.get("offer") else "Unknown prize",
      "sensor": SENSOR,
    }


@pytest.mark.asyncio
async def test_blueprint_stops_before_notifications_and_after_actions_when_scratching_fails():
  hass = HomeAssistant("/tmp")
  hass.states.async_set(SENSOR, "on")
  calls = []

  async def before(call):
    calls.append("before")

  async def scratch(call):
    calls.append("scratch")
    raise HomeAssistantError("Scratch failed")

  async def after(call):
    calls.append("after")

  async def notify(call):
    calls.append("notification")

  hass.services.async_register("test", "before", before)
  hass.services.async_register("test", "after", after)
  hass.services.async_register(DOMAIN, "scratch_scratchcard", scratch, supports_response=SupportsResponse.OPTIONAL)
  hass.services.async_register("persistent_notification", "create", notify)
  automation = load_blueprint(
    None,
    pre_actions=[{"action": "test.before"}],
    actions=[{"action": "test.after"}],
  )
  script = Script(hass, automation["actions"], "scratchcard_test", "automation")

  with pytest.raises(HomeAssistantError, match="Scratch failed"):
    await script.async_run(context=Context())

  assert calls == ["before", "scratch"]
