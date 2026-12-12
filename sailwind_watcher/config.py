"""Runtime configuration and Sailwind domain constants."""

import json
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

# Sailwind Currency enum indices (Assembly-CSharp.Currency)
CURRENCY_LIONS = 0
CURRENCY_DRAGONS = 1
CURRENCY_CROWNS = 2
CURRENCY_GOLD = 3

CURRENCY_META = {
  CURRENCY_LIONS: {"code": "L", "key": "currency_lions", "region": "Al'Ankh"},
  CURRENCY_DRAGONS: {"code": "D", "key": "currency_dragons", "region": "Emerald Arch"},
  CURRENCY_CROWNS: {"code": "C", "key": "currency_crowns", "region": "Aestrin"},
  CURRENCY_GOLD: {"code": "G", "key": "currency_gold", "region": "Gold"},
}

# Fallback mapping from config island group prefix to Sailwind PortRegion/Currency index
REGION_TO_CURRENCY = {
  "Al'Ankh": CURRENCY_LIONS,
  "Emerald Arch": CURRENCY_DRAGONS,
  "Fire Fish Lagoon": CURRENCY_DRAGONS,
  "Aestrin": CURRENCY_CROWNS,
  "Happy Bay": CURRENCY_CROWNS,
  "Chronos": CURRENCY_CROWNS,
}

REPUTATION_REGIONS = (
  (CURRENCY_LIONS, "Al'Ankh"),
  (CURRENCY_DRAGONS, "Emerald Arch"),
  (CURRENCY_CROWNS, "Aestrin"),
)

# Exact thresholds from Assembly-CSharp PlayerReputation.GetRequiredRep
REPUTATION_THRESHOLDS = (
  0, 300, 1200, 3600, 9000, 18000, 36000, 72000, 144000, 288000, 576000,
)

RETAIL_DISCOUNT_PER_LEVEL = 0.05
MAX_REPUTATION_LEVEL = 10


def reputation_to_level(points):
  """Convert raw Sailwind reputation points to guild level (0..10)."""
  level = 0
  for idx, threshold in enumerate(REPUTATION_THRESHOLDS):
    if points >= threshold:
      level = idx
  return level


def retail_discount_for_level(level):
  """Return retail purchase discount fraction (0.00..0.50) for guild level."""
  clamped = max(0, min(MAX_REPUTATION_LEVEL, int(level)))
  return round(clamped * RETAIL_DISCOUNT_PER_LEVEL, 4)


def load_config(path=DEFAULT_CONFIG_PATH):
  """Load config.json from disk."""
  with open(path, "r", encoding="utf-8") as handle:
    return json.load(handle)


class Products:
  """Catalog of tradable products ordered identically to game memory."""

  def __init__(self, products_data):
    self.data = products_data
    self.names = list(products_data.keys())

  @staticmethod
  def is_tradable(name):
    return not name.startswith("---")


class IslandGroups:
  """Island group, region, currency, and cargo-transport metadata."""

  def __init__(self, groups, cargo_transport_markets=None, coordinates=None):
    self.groups = groups
    self.cargo_transport_markets = set(cargo_transport_markets or [])
    self.coordinates = coordinates or {}
    self._market_to_group = {
      island: group
      for group, islands in groups.items()
      for island in islands
    }

  def has_cargo_transport(self, market_name):
    return market_name in self.cargo_transport_markets

  def get_group(self, market_name):
    return self._market_to_group.get(market_name)

  def get_region(self, market_name):
    group = self.get_group(market_name)
    if not group:
      return None
    return group.split(" (Group ", 1)[0]

  def get_currency_index(self, market_name):
    region = self.get_region(market_name)
    return REGION_TO_CURRENCY.get(region, CURRENCY_LIONS)

  def get_coordinates(self, market_name):
    point = self.coordinates.get(market_name)
    if not point:
      return None
    return (point["longitude"], point["latitude"])
