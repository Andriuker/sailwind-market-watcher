"""Core domain models for Sailwind markets, products, and player state."""

import math

from sailwind_watcher.config import (
  CURRENCY_LIONS,
  CURRENCY_META,
  reputation_to_level,
  retail_discount_for_level,
)
from sailwind_watcher.currency import CurrencyState

BUY_SPREAD_MULTIPLIER = 1.023


class Product:
  """Represents a product in a market and its pricing/supply calculations."""

  def __init__(self, name, supply_address, pm, limit, market_name, product_specs):
    self.name = name
    self.supply_address = supply_address
    self.pm = pm
    self.limit = limit
    self.market_name = market_name
    self.volume, self.weight, self.raw_price = product_specs
    self.update_product()

  def update_product(self, conversion_rate=311.0):
    raw_supply = self.pm.read_float(self.supply_address)
    self.supply = float(raw_supply)
    self.amnt = max(0, math.floor(self.supply - self.limit + 1))
    self.base_price = self.raw_price * conversion_rate
    self.sell_price = self.calc_sell_price(self.supply)
    self.buy_price = math.ceil(self.sell_price * BUY_SPREAD_MULTIPLIER)

  def calc_sell_price(self, supply):
    base = self.base_price
    coeff = 0.38 if supply > 0.5 else -1.68
    price = (coeff * base / 10000) * (supply ** 2) - (abs(coeff) * base / 50) * supply + base
    return math.ceil(price)

  def unit_buy_price(self, offset_index=0, retail_discount=0.0):
    raw_sell = self.calc_sell_price(self.supply - offset_index)
    return math.ceil(raw_sell * BUY_SPREAD_MULTIPLIER * (1.0 - retail_discount))

  def calculate_buy_mult(self, quantity, retail_discount=0.0):
    return sum(self.unit_buy_price(i, retail_discount) for i in range(quantity))

  def calculate_sell_mult(self, quantity):
    return sum(math.ceil(self.calc_sell_price(self.supply + i)) for i in range(quantity))

  def max_quantity_for_principal(self, principal, retail_discount=0.0):
    if self.amnt <= 0:
      return 0
    count = 0
    total_cost = 0
    while count < self.amnt:
      total_cost += self.unit_buy_price(count, retail_discount)
      if total_cost > principal:
        break
      count += 1
    return count

  def max_quantity(self, player, quantity_type="principal", retail_discount=0.0, principal_override=None):
    if quantity_type == "mass":
      return math.floor(player.mass_limit / self.weight)
    if quantity_type == "volume":
      return math.floor(player.volume_limit / self.volume)
    budget = player.principal if principal_override is None else principal_override
    return self.max_quantity_for_principal(budget, retail_discount)


class Market:
  """Represents an in-game island market."""

  def __init__(self, name, index, limit, products, currency_index=CURRENCY_LIONS, base=0):
    self.name = name
    self.index = index
    self.limit = limit
    self.products = products
    self.currency_index = currency_index
    self.base = base
    self._products_by_name = {product.name: product for product in products}

  def get_product(self, name):
    return self._products_by_name.get(name)

  def update_products(self, conversion_rate):
    for product in self.products:
      product.update_product(conversion_rate)


class Player:
  """Player constraints, currency balances, exchange rates, and guild reputation."""

  def __init__(self, settings=None):
    cfg = settings or {}
    self.principal = float(cfg.get("principal", 10000))
    self.conversion_rate = float(cfg.get("conversion_rate", 34.22))
    self.mass_limit = float(cfg.get("mass_limit", 4000))
    self.volume_limit = float(cfg.get("volume_limit", 120))
    self.min_profit = float(cfg.get("min_profit", 200))
    self.reputation_levels = dict(cfg.get("reputation_levels", {
      "Al'Ankh": 0,
      "Emerald Arch": 0,
      "Aestrin": 0,
    }))
    self.reputation_points = {0: 0, 1: 0, 2: 0, 3: 0}
    self.currency_state = CurrencyState()
    self.use_live_currency = False
    self.simulate_principal = False

  def update(self, principal, conversion_rate, mass_limit, volume_limit, min_profit):
    self.principal = principal
    self.conversion_rate = conversion_rate
    self.mass_limit = mass_limit
    self.volume_limit = volume_limit
    self.min_profit = min_profit

  def apply_live_state(self, raw_rates, exchange_fee, balances, rep_points):
    """Apply live values read from Sailwind memory."""
    self.currency_state = CurrencyState(
      raw_rates=tuple(raw_rates),
      exchange_fee=float(exchange_fee),
      balances=dict(balances),
    )
    self.reputation_points = dict(rep_points)
    for currency_idx, meta in CURRENCY_META.items():
      region_name = meta["region"]
      if region_name in self.reputation_levels:
        self.reputation_levels[region_name] = reputation_to_level(
          self.reputation_points.get(currency_idx, 0)
        )

  def conversion_rate_for(self, currency_index):
    if self.use_live_currency:
      return self.currency_state.rate_vs_gold(currency_index)
    return self.conversion_rate

  def principal_for(self, currency_index):
    if self.use_live_currency and not self.simulate_principal:
      return float(self.currency_state.balance_for(currency_index))
    return self.principal

  def get_retail_discount(self, region_name):
    level = self.reputation_levels.get(region_name, 0)
    return retail_discount_for_level(level)

  def clone_with_principal(self, principal, currency_index=None):
    copy = Player()
    copy.update(
      principal, self.conversion_rate, self.mass_limit,
      self.volume_limit, self.min_profit,
    )
    copy.reputation_levels = dict(self.reputation_levels)
    copy.reputation_points = dict(self.reputation_points)
    balances = dict(self.currency_state.balances)
    if currency_index is not None:
      balances[currency_index] = principal
    copy.currency_state = CurrencyState(
      raw_rates=self.currency_state.raw_rates,
      exchange_fee=self.currency_state.exchange_fee,
      balances=balances,
    )
    copy.use_live_currency = self.use_live_currency
    copy.simulate_principal = self.simulate_principal
    return copy
