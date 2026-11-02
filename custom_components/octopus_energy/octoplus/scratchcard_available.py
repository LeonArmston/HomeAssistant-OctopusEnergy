import logging

from aiohttp import ClientError
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity import generate_entity_id
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ..api_client import ApiException, OctopusEnergyApiClient
from ..const import DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE, DOMAIN
from . import is_scratchcard_available
from .base import OctopusEnergyOctoplusSensor

_LOGGER = logging.getLogger(__name__)


class OctopusEnergyOctoplusScratchcardAvailable(CoordinatorEntity, OctopusEnergyOctoplusSensor, BinarySensorEntity):
  """Sensor indicating whether an Octoplus scratchcard is available to scratch."""

  def __init__(self, hass: HomeAssistant, coordinator, client: OctopusEnergyApiClient, account_id: str):
    CoordinatorEntity.__init__(self, coordinator)
    OctopusEnergyOctoplusSensor.__init__(self, account_id)
    self._hass = hass
    self._account_id = account_id
    self._client = client
    self.entity_id = generate_entity_id("binary_sensor.{}", self.unique_id, hass=hass)

  @property
  def unique_id(self):
    return f"octopus_energy_{self._account_id}_octoplus_scratchcard_available"

  @property
  def name(self):
    return f"Octoplus Scratchcard Available ({self._account_id})"

  @property
  def icon(self):
    return "mdi:ticket"

  @property
  def available(self):
    return super().available and self.coordinator.data is not None

  @property
  def is_on(self):
    result = self.coordinator.data
    return is_scratchcard_available(result.data if result is not None else None)

  @property
  def extra_state_attributes(self):
    result = self.coordinator.data
    if result is None or result.data is None:
      return {}

    data = result.data.model_dump()
    session = data["activeSession"] or {}
    scratchcard = data["scratchcard"] or {}
    offer = scratchcard.get("offer") or {}
    prize = scratchcard.get("prize") or {}
    return {
      "starts_at": session.get("startsAt"),
      "ends_at": session.get("endsAt"),
      "session_external_reference": session.get("externalReference"),
      "scratchcard_external_reference": scratchcard.get("externalReference"),
      "scratchcard_status": scratchcard.get("status"),
      "offer_slug": offer.get("slug"),
      "feature_display_text": offer.get("featureDisplayText"),
      "prize_type": prize.get("typename"),
    }

  async def _async_refresh_scratchcard(self) -> None:
    self._hass.data[DOMAIN][self._account_id][DATA_OCTOPLUS_SCRATCHCARD_FORCE_UPDATE] = True
    try:
      await self.coordinator.async_refresh()
    except (ApiException, ClientError, HomeAssistantError, TimeoutError) as err:
      _LOGGER.warning("Failed to refresh scratchcard data after the action: %s", err)

  async def async_scratch_scratchcard(self):
    """Scratch the active Octoplus scratchcard."""
    result = self.coordinator.data
    if result is None or result.data is None or result.data.activeSession is None:
      raise ServiceValidationError(translation_domain=DOMAIN, translation_key="octoplus_scratchcard_no_active_session")
    if result.data.scratchcard is not None:
      raise ServiceValidationError(translation_domain=DOMAIN, translation_key="octoplus_scratchcard_already_scratched")

    session_ref = result.data.activeSession.externalReference
    if not session_ref:
      raise ServiceValidationError(translation_domain=DOMAIN, translation_key="octoplus_scratchcard_no_session_reference")

    scratchcard = await self._client.async_scratch_scratchcard(self._account_id, session_ref)
    await self._async_refresh_scratchcard()
    return { "scratchcard": scratchcard }

  async def async_claim_scratchcard(self):
    """Claim the reward from the scratched Octoplus scratchcard."""
    result = self.coordinator.data
    if result is None or result.data is None or result.data.scratchcard is None:
      raise ServiceValidationError(translation_domain=DOMAIN, translation_key="octoplus_scratchcard_no_card_to_claim")

    offer = result.data.scratchcard.offer
    if offer is None or not offer.slug:
      raise ServiceValidationError(translation_domain=DOMAIN, translation_key="octoplus_scratchcard_no_offer_slug")

    reward_id = await self._client.async_claim_scratchcard(self._account_id, offer.slug)
    await self._async_refresh_scratchcard()
    return { "reward_id": reward_id }
