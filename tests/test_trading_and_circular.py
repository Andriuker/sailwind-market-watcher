import math

import pytest

from sailwind_watcher.circular import (
  _next_leg_principal,
  _profit_in_origin_currency,
  can_close_route,
  generate_circular_routes,
  map_distance,
  refresh_circular_route,
  segment_passes_point,
  segments_intersect,
  sort_circular_routes,
)
from sailwind_watcher.config import CURRENCY_CROWNS, CURRENCY_LIONS, IslandGroups
from sailwind_watcher.models import Market, Player, Product
from sailwind_watcher.trading import (
  calculate_trade_metrics,
  calculate_trade_options,
  convert_numeric,
  generate_trade_routes,
  get_profit_tag,
  sort_trade_routes,
  summarize_best_deals,
)


class DictMem:
  def __init__(self, values):
    self.values = dict(values)

  def read_float(self, addr):
    return self.values[addr]


def _make_market(name, supplies, limit=1.0, currency=CURRENCY_LIONS, rate=40.0, extra_specs=None):
  specs = {
    "Salmon": [3, 23, 3.71],
    "Spices": [4, 40, 6.66],
    "---": [10, 100, 0.1],
  }
  if extra_specs:
    specs.update(extra_specs)
  mem = DictMem({i: supplies.get(k, 0.0) for i, k in enumerate(specs)})
  prods = [Product(k, i, mem, limit, name, specs[k]) for i, k in enumerate(specs)]
  m = Market(name, 0, limit, prods, currency_index=currency)
  m.update_products(rate)
  return m, mem


def _groups():
  return IslandGroups(
    groups={
      "Al'Ankh (Group 1)": ["Gold Rock City", "Al'Nilem", "Neverdin"],
      "Aestrin (Group 2)": ["Fort Aestrin"],
    },
    cargo_transport_markets=["Gold Rock City", "Al'Nilem", "Fort Aestrin"],
    coordinates={
      "Gold Rock City": {"longitude": 0.0, "latitude": 0.0},
      "Al'Nilem": {"longitude": 1.0, "latitude": 0.0},
      "Neverdin": {"longitude": 0.5, "latitude": 1.0},
      "Fort Aestrin": {"longitude": 5.0, "latitude": 5.0},
    },
  )


def test_trade_metrics_exact_values_and_edges():
  groups = _groups()
  m_a, _ = _make_market("Gold Rock City", {"Salmon": 10.0, "Spices": 0.0}, limit=1.0, currency=CURRENCY_LIONS, rate=40.0)
  m_b, _ = _make_market("Al'Nilem", {"Salmon": -5.0, "Spices": 25.0}, limit=1.0, currency=CURRENCY_LIONS, rate=40.0)
  m_c, _ = _make_market("Fort Aestrin", {"Salmon": -5.0, "Spices": 0.0}, limit=1.0, currency=CURRENCY_CROWNS, rate=80.0)

  player = Player({"principal": 10000, "mass_limit": 4000, "volume_limit": 120, "min_profit": 10})
  metrics = calculate_trade_metrics(m_a, m_b, m_a.get_product("Salmon"), player, groups)
  assert metrics is not None
  # Destination capacity = floor(1.0 - (-5.0)) = 6
  expected_qty = 6
  expected_buy = m_a.get_product("Salmon").calculate_buy_mult(expected_qty, 0.0)
  expected_sell = m_b.get_product("Salmon").calculate_sell_mult(expected_qty)
  expected_profit = expected_sell - expected_buy
  assert metrics["Qnty"] == f"{expected_qty}/{m_a.get_product('Salmon').amnt}"
  assert metrics["$_Buy"] == expected_buy
  assert metrics["$_Sell"] == expected_sell
  assert metrics["$Profit"] == expected_profit
  assert metrics["Profit %"] == round((expected_profit / expected_buy) * 100, 1)
  assert metrics["$/Pound"] == round(expected_profit / (23 * expected_qty), 1)
  assert metrics["$/Item"] == round(expected_profit / expected_qty, 1)
  assert metrics["Buy Currency"] == "L"
  assert metrics["Sell Currency"] == "L"

  # Edge cases: placeholder, missing in end market, zero stock, zero destination capacity, zero weight
  assert calculate_trade_metrics(m_a, m_b, m_a.get_product("---"), player, groups) is None
  empty_market = Market("Al'Nilem", 1, 1.0, [])
  assert calculate_trade_metrics(m_a, empty_market, m_a.get_product("Salmon"), player, groups) is None
  assert calculate_trade_metrics(m_a, m_b, m_a.get_product("Spices"), player, groups) is None
  full_dest, _ = _make_market("Al'Nilem", {"Salmon": 5.0}, limit=1.0)
  assert calculate_trade_metrics(m_a, full_dest, m_a.get_product("Salmon"), player, groups) is None

  # Exact min_profit boundary
  player.min_profit = expected_profit
  opts = calculate_trade_options(m_a, m_b, player, groups)
  assert len(opts) == 1
  player.min_profit = expected_profit + 1
  assert calculate_trade_options(m_a, m_b, player, groups) == []

  # Cross-currency with live exchange rates: 1 Lion = 2 Crowns, 1% fee
  player.min_profit = 1
  player.apply_live_state(
    raw_rates=(0.20, 2.00, 0.40, 0.005),
    exchange_fee=0.01,
    balances={0: 10000, 1: 0, 2: 5000, 3: 0},
    rep_points={0: 36000, 1: 0, 2: 0, 3: 0},
  )
  player.use_live_currency = True
  metrics_cross = calculate_trade_metrics(m_a, m_c, m_a.get_product("Salmon"), player, groups)
  assert metrics_cross is not None
  assert metrics_cross["Buy Currency"] == "L"
  assert metrics_cross["Sell Currency"] == "C"
  expected_conv = math.floor(metrics_cross["$_Sell"] * (0.20 / 0.40) * 0.99)
  assert metrics_cross["$_Sell_Converted"] == expected_conv


def test_generate_sort_tags_and_best_deals():
  groups = _groups()
  m_a, _ = _make_market("Gold Rock City", {"Salmon": 25.0, "Spices": 0.0})
  m_b, _ = _make_market("Al'Nilem", {"Salmon": -10.0, "Spices": 25.0})
  player = Player({"principal": 10000, "mass_limit": 4000, "volume_limit": 120, "min_profit": 1})
  routes = generate_trade_routes(["Al'Ankh (Group 1)"], ["Al'Ankh (Group 1)"], player, [m_a, m_b], groups)
  assert len(routes) >= 2

  # Dual-sort tie-breaker check
  synthetic = [
    {"Start Market": "A", "End Market": "B", "$Profit": 100, "Profit %": 10, "$/Pound": 1, "$/Item": 1},
    {"Start Market": "A", "End Market": "C", "$Profit": 300, "Profit %": 30, "$/Pound": 3, "$/Item": 3},
    {"Start Market": "B", "End Market": "A", "$Profit": 200, "Profit %": 20, "$/Pound": 2, "$/Item": 2},
  ]
  sort_trade_routes(
    synthetic,
    {"primary_col": "From", "primary_reverse": False, "secondary_col": "$Profit", "secondary_reverse": True},
    single_sort=False,
  )
  assert [r["End Market"] for r in synthetic] == ["C", "B", "A"]

  # Single sort ignores secondary
  synthetic2 = [
    {"Start Market": "A", "End Market": "B", "$Profit": 100, "Profit %": 10, "$/Pound": 1, "$/Item": 1},
    {"Start Market": "A", "End Market": "C", "$Profit": 300, "Profit %": 30, "$/Pound": 3, "$/Item": 3},
  ]
  sort_trade_routes(
    synthetic2,
    {"primary_col": "From", "primary_reverse": False, "secondary_col": "$Profit", "secondary_reverse": True},
  )
  assert [r["End Market"] for r in synthetic2] == ["B", "C"]
  assert convert_numeric("$1,234.5") == 1234.5
  assert convert_numeric("abc") == "abc"

  # Profit tag exact boundaries and defaults
  settings = {"colored_text": True, "green_threshold": 10, "blue_threshold": 100}
  assert get_profit_tag(101, settings) == "high-profit"
  assert get_profit_tag(100, settings) == "profit"
  assert get_profit_tag(11, settings) == "profit"
  assert get_profit_tag(10, settings) == "neutral"
  assert get_profit_tag(0, settings) == "neutral"
  assert get_profit_tag(-0.1, settings) == "loss"
  assert get_profit_tag(150, {}) == "high-profit"
  assert get_profit_tag(0, {}) == "neutral"
  assert get_profit_tag(150, {"colored_text": False}) == "default"

  deals = summarize_best_deals(routes)
  assert deals["profit"]["$Profit"] == max(r["$Profit"] for r in routes)
  assert summarize_best_deals([]) is None


def test_geometry_and_circular_routes():
  assert segments_intersect((0, 0), (2, 2), (0, 2), (2, 0)) is True
  assert segments_intersect((0, 0), (1, 0), (0, 1), (1, 1)) is False
  assert segments_intersect((0, 0), (2, 0), (1, 0), (3, 0)) is True
  assert segment_passes_point((0, 0), (2, 0), (1, 0.01)) is True
  assert segment_passes_point((0, 0), (0, 0), (0, 0)) is False
  assert segment_passes_point((0, 0), (2, 0), (3, 0)) is False

  groups = _groups()
  m_a, mem_a = _make_market("Gold Rock City", {"Salmon": 25.0, "Spices": -10.0})
  m_b, _ = _make_market("Al'Nilem", {"Salmon": -10.0, "Spices": 25.0})
  m_c, _ = _make_market("Neverdin", {"Salmon": 20.0, "Spices": -10.0})
  player = Player({"principal": 10000, "mass_limit": 4000, "volume_limit": 120, "min_profit": 1})

  assert map_distance(m_a, m_b, groups) == pytest.approx(1.0)
  routes = generate_circular_routes(
    ["Al'Ankh (Group 1)"], ["Al'Ankh (Group 1)"], "Gold Rock City", 3, player, [m_a, m_b, m_c], groups
  )
  assert len(routes) >= 1
  sort_circular_routes(routes, {"column": "$Profit", "reverse": True})
  assert routes[0]["Origin"] == "Gold Rock City"

  cargo_routes = generate_circular_routes(
    ["Al'Ankh (Group 1)"], ["Al'Ankh (Group 1)"], "Gold Rock City", 3, player, [m_a, m_b, m_c], groups,
    cargo_transport_only=True,
  )
  assert all(leg["End Market"] != "Neverdin" for r in cargo_routes for leg in r["Legs"])

  m_map = {m.name: m for m in (m_a, m_b, m_c)}
  init_prods = [leg["Product"] for leg in routes[0]["Legs"]]
  stale = refresh_circular_route(routes[0], init_prods, m_map, player, groups, auto_update_best=True)
  assert stale is False
  stale_fixed = refresh_circular_route(routes[0], init_prods, m_map, player, groups, auto_update_best=False)
  assert stale_fixed is False

  mem_a.values[0] = -20.0
  m_a.update_products(40.0)
  assert refresh_circular_route(routes[0], init_prods, m_map, player, groups, auto_update_best=False) is True


def test_circular_routes_cross_currency_conversion():
  groups = _groups()
  m_a, _ = _make_market("Gold Rock City", {"Salmon": 25.0, "Spices": -10.0}, currency=CURRENCY_LIONS, rate=40.0)
  m_c, _ = _make_market("Fort Aestrin", {"Salmon": -10.0, "Spices": 25.0}, currency=CURRENCY_CROWNS, rate=80.0)
  player = Player({"principal": 10000, "mass_limit": 4000, "volume_limit": 120, "min_profit": 1})
  player.apply_live_state(
    raw_rates=(0.20, 2.00, 0.40, 0.005),
    exchange_fee=0.01,
    balances={0: 10000, 1: 0, 2: 5000, 3: 0},
    rep_points={0: 0, 1: 0, 2: 0, 3: 0},
  )
  player.use_live_currency = True
  routes = generate_circular_routes(
    ["Al'Ankh (Group 1)"], ["Aestrin (Group 2)"], "Gold Rock City", 3, player, [m_a, m_c], groups,
  )
  assert len(routes) == 1
  route = routes[0]
  assert route["Currency"] == "L"
  leg_out, leg_ret = route["Legs"]
  assert leg_out["Buy Currency"] == "L" and leg_out["Sell Currency"] == "C"
  assert leg_ret["Buy Currency"] == "C" and leg_ret["Sell Currency"] == "L"
  expected_return_lions = math.floor(leg_ret["$Profit"] * (0.20 / 0.40))
  assert route["$Return"] == expected_return_lions
  assert route["$Profit"] == leg_out["$Profit"] + expected_return_lions

  # Refresh keeps identical cross-currency totals
  m_map = {m_a.name: m_a, m_c.name: m_c}
  init_prods = [leg["Product"] for leg in route["Legs"]]
  assert refresh_circular_route(route, init_prods, m_map, player, groups, auto_update_best=True) is False
  assert route["Currency"] == "L"
  assert route["$Return"] == expected_return_lions
  assert route["$Profit"] == leg_out["$Profit"] + expected_return_lions

  # Direct unit assertions for cross-currency principal carry-over and profit conversion
  leg_sample = {"$_Buy": 400, "$_Sell": 1200, "$Profit": 200}
  assert _next_leg_principal(1000, leg_sample, m_a, m_a, player) == 1200
  assert _next_leg_principal(1000, leg_sample, m_a, m_c, player) == math.floor(600 * 2.0 * 0.99) + 1200
  assert _next_leg_principal(200, leg_sample, m_a, m_c, player) == 1200
  assert _profit_in_origin_currency(500, CURRENCY_LIONS, CURRENCY_LIONS, player) == 500
  assert _profit_in_origin_currency(500, CURRENCY_CROWNS, CURRENCY_LIONS, player) == 250
  player.use_live_currency = False
  assert _next_leg_principal(1000, leg_sample, m_a, m_c, player) == 1200
  assert _profit_in_origin_currency(500, CURRENCY_CROWNS, CURRENCY_LIONS, player) == 500
