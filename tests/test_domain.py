import math

import pytest

from sailwind_watcher.config import (
  CURRENCY_CROWNS,
  CURRENCY_DRAGONS,
  CURRENCY_GOLD,
  CURRENCY_LIONS,
  IslandGroups,
  Products,
  load_config,
  reputation_to_level,
  retail_discount_for_level,
)
from sailwind_watcher.currency import CurrencyState
from sailwind_watcher.models import Market, Player, Product


class StubMem:
  def __init__(self, floats):
    self.floats = dict(floats)

  def read_float(self, addr):
    return self.floats[addr]


def test_reputation_to_level_and_discount():
  assert reputation_to_level(-5) == 0
  assert reputation_to_level(0) == 0
  assert reputation_to_level(299) == 0
  assert reputation_to_level(300) == 1
  assert reputation_to_level(1278) == 2
  assert reputation_to_level(38133) == 6
  assert reputation_to_level(576000) == 10
  assert reputation_to_level(999999) == 10
  assert retail_discount_for_level(0) == 0.0
  assert retail_discount_for_level(6) == 0.3
  assert retail_discount_for_level(15) == 0.5
  assert retail_discount_for_level(-3) == 0.0


def test_config_and_island_groups():
  cfg = load_config()
  products = Products(cfg["products"])
  assert len(products.names) == 64
  assert products.is_tradable("Salmon") is True
  assert products.is_tradable("---") is False
  groups = IslandGroups(
    cfg["island_groups"],
    cfg["cargo_transport_markets"],
    cfg["coordinates"],
  )
  assert groups.has_cargo_transport("Fort Aestrin") is True
  assert groups.has_cargo_transport("Oasis") is True
  assert groups.has_cargo_transport("Chronos") is False
  assert groups.get_group("Gold Rock City") == "Al'Ankh (Group 1)"
  assert groups.get_region("Gold Rock City") == "Al'Ankh"
  assert groups.get_region("Unknown") is None
  assert groups.get_currency_index("Gold Rock City") == CURRENCY_LIONS
  assert groups.get_currency_index("Fire Fish Town") == CURRENCY_DRAGONS
  assert groups.get_currency_index("Happy Bay") == CURRENCY_CROWNS
  assert groups.get_coordinates("Gold Rock City") is not None
  assert groups.get_coordinates("Unknown") is None


def test_currency_state_rates_and_conversion():
  rates = (0.20, 2.00, 0.40, 0.005)
  state = CurrencyState(
    raw_rates=rates,
    exchange_fee=0.01,
    balances={0: 9702, 1: 19, 2: 30934, 3: 0},
  )
  assert state.rate_vs_gold(CURRENCY_LIONS) == pytest.approx(40.0)
  assert state.rate_vs_gold(CURRENCY_DRAGONS) == pytest.approx(400.0)
  assert state.rate_vs_gold(CURRENCY_CROWNS) == pytest.approx(80.0)
  assert state.exchange_rate(CURRENCY_LIONS, CURRENCY_LIONS, include_fee=True) == 1.0
  assert state.exchange_rate(CURRENCY_LIONS, CURRENCY_CROWNS, include_fee=False) == pytest.approx(2.0)
  assert state.exchange_rate(CURRENCY_LIONS, CURRENCY_CROWNS, include_fee=True) == pytest.approx(1.98)
  assert state.convert(100, CURRENCY_LIONS, CURRENCY_CROWNS) == pytest.approx(200.0)
  assert state.convert(100, CURRENCY_LIONS, CURRENCY_CROWNS, include_fee=True) == pytest.approx(198.0)
  assert state.balance_for(CURRENCY_CROWNS) == 30934
  assert state.balance_for(99) == 0
  assert state.code_for(CURRENCY_DRAGONS) == "D"

  zero_state = CurrencyState(raw_rates=(0.0, 0.0, 0.0, 0.0))
  assert zero_state.rate_vs_gold(CURRENCY_LIONS) == 1.0
  assert zero_state.exchange_rate(CURRENCY_LIONS, CURRENCY_CROWNS) == 1.0


def test_product_pricing_exact_boundaries():
  pm = StubMem({0x10: 10.0})
  prod = Product("TestGood", 0x10, pm, 1.0, "Gold Rock City", [2, 10, 10.0])
  prod.update_product(100.0)
  # base_price = 1000.0; supply = 10.0 (> 0.5 -> coeff = 0.38)
  expected_sell_10 = math.ceil((0.38 * 1000 / 10000) * 100 - (0.38 * 1000 / 50) * 10 + 1000)
  assert prod.sell_price == expected_sell_10
  # Boundary supply == 0.5 uses coeff = -1.68
  expected_half = math.ceil((-1.68 * 1000 / 10000) * 0.25 - (1.68 * 1000 / 50) * 0.5 + 1000)
  assert prod.calc_sell_price(0.5) == expected_half
  # Supply < 0 uses coeff = -1.68
  expected_neg = math.ceil((-1.68 * 1000 / 10000) * 100 - (1.68 * 1000 / 50) * (-10) + 1000)
  assert prod.calc_sell_price(-10.0) == expected_neg

  # unit_buy_price default offset 0 and offset 1 differ as supply decreases
  u0 = prod.unit_buy_price()
  u1 = prod.unit_buy_price(1)
  assert u0 == math.ceil(prod.calc_sell_price(10.0) * 1.023)
  assert u1 == math.ceil(prod.calc_sell_price(9.0) * 1.023)
  assert u1 > u0
  assert prod.calculate_buy_mult(2, 0.0) == u0 + u1
  assert prod.calculate_buy_mult(2, 0.1) < prod.calculate_buy_mult(2, 0.0)

  # calculate_sell_mult sums supply + i
  s0 = prod.calc_sell_price(10.0)
  s1 = prod.calc_sell_price(11.0)
  assert s1 < s0
  assert prod.calculate_sell_mult(2) == s0 + s1

  # Exact principal boundary: exact cost buys 2, cost - 1 buys 1
  cost2 = prod.calculate_buy_mult(2, 0.0)
  assert prod.max_quantity_for_principal(cost2) == 2
  assert prod.max_quantity_for_principal(cost2 - 1) == 1

  # amnt == 0 returns 0
  pm.floats[0x10] = 0.0
  prod.update_product(100.0)
  assert prod.amnt == 0
  assert prod.max_quantity_for_principal(999999) == 0
  # amnt == 1 returns 1 when affordable
  pm.floats[0x10] = 1.0
  prod.update_product(100.0)
  assert prod.amnt == 1
  assert prod.max_quantity_for_principal(999999) == 1


def test_market_and_player_defaults_and_live_state():
  pm = StubMem({0x10: 5.0})
  prod = Product("Salmon", 0x10, pm, 1.0, "Gold Rock City", [3, 23, 3.71011])
  market = Market("Gold Rock City", 0, 1.0, [prod], currency_index=CURRENCY_LIONS)
  assert market.base == 0
  assert market.get_product("Salmon") is prod
  market.update_products(40.0)

  default_player = Player()
  assert default_player.reputation_levels == {"Al'Ankh": 0, "Emerald Arch": 0, "Aestrin": 0}
  assert default_player.reputation_points == {0: 0, 1: 0, 2: 0, 3: 0}
  assert default_player.get_retail_discount("Unknown") == 0.0
  assert prod.max_quantity(default_player, "mass") == math.floor(4000 / 23)
  assert prod.max_quantity(default_player, "volume") == math.floor(120 / 3)
  assert prod.max_quantity(default_player, "principal", principal_override=0) == 0

  default_player.apply_live_state(
    raw_rates=(0.20, 2.00, 0.40, 0.005),
    exchange_fee=0.01,
    balances={0: 9702, 1: 19, 2: 30934, 3: 0},
    rep_points={0: 38133, 2: 1278},
  )
  default_player.use_live_currency = True
  assert default_player.reputation_levels == {"Al'Ankh": 6, "Emerald Arch": 0, "Aestrin": 2}
  assert default_player.get_retail_discount("Al'Ankh") == 0.3
  assert default_player.conversion_rate_for(CURRENCY_CROWNS) == pytest.approx(80.0)
  assert default_player.principal_for(CURRENCY_CROWNS) == 30934.0
  cloned = default_player.clone_with_principal(1500, CURRENCY_LIONS)
  assert cloned.principal_for(CURRENCY_LIONS) == 1500.0
  assert cloned.principal_for(CURRENCY_CROWNS) == 30934.0

  # Simulate budget overrides live balance while keeping live rates
  default_player.simulate_principal = True
  default_player.principal = 50000.0
  assert default_player.principal_for(CURRENCY_LIONS) == 50000.0
  assert default_player.principal_for(CURRENCY_CROWNS) == 50000.0
  assert default_player.conversion_rate_for(CURRENCY_CROWNS) == pytest.approx(80.0)
  cloned_sim = default_player.clone_with_principal(12345.0, CURRENCY_LIONS)
  assert cloned_sim.simulate_principal is True
  assert cloned_sim.principal_for(CURRENCY_CROWNS) == 12345.0
