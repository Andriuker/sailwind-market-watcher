"""Trade opportunity calculations, sorting, profit tags, and best deals."""

import math

from sailwind_watcher.config import Products


def _convert_sell_to_buy_currency(sell_total, start_market, end_market, player):
  if not player.use_live_currency:
    return sell_total
  if start_market.currency_index == end_market.currency_index:
    return sell_total
  converted = player.currency_state.convert(
    sell_total,
    end_market.currency_index,
    start_market.currency_index,
    include_fee=True,
  )
  return math.floor(converted)


def calculate_trade_metrics(start_market, end_market, product, player, island_groups):
  """Calculate profit metrics for trading a single product between two markets."""
  if not Products.is_tradable(product.name):
    return None
  start_product = start_market.get_product(product.name)
  end_product = end_market.get_product(product.name)
  if not start_product or not end_product or start_product.amnt <= 0:
    return None

  start_region = island_groups.get_region(start_market.name)
  retail_discount = player.get_retail_discount(start_region)
  destination_capacity = max(0, math.floor(end_product.limit - end_product.supply))
  budget = player.principal_for(start_market.currency_index)
  max_qty = min(
    start_product.max_quantity(player, "principal", retail_discount, budget),
    start_product.max_quantity(player, "mass"),
    start_product.max_quantity(player, "volume"),
    destination_capacity,
  )
  if max_qty <= 0:
    return None

  total_buy = start_product.calculate_buy_mult(max_qty, retail_discount)
  total_sell_native = end_product.calculate_sell_mult(max_qty)
  total_sell_converted = _convert_sell_to_buy_currency(
    total_sell_native, start_market, end_market, player
  )
  profit = total_sell_converted - total_buy
  profit_per_pound = profit / (start_product.weight * max_qty) if start_product.weight else 0
  profit_per_item = profit / max_qty
  profit_percent = round((profit / total_buy) * 100, 1) if total_buy else 0
  buy_code = player.currency_state.code_for(start_market.currency_index)
  sell_code = player.currency_state.code_for(end_market.currency_index)
  return {
    "Start Market": start_market.name,
    "End Market": end_market.name,
    "Product": product.name,
    "Qnty": f"{max_qty}/{start_product.amnt}",
    "$_Buy": total_buy,
    "$_Sell": total_sell_native,
    "$_Sell_Converted": total_sell_converted,
    "Buy Currency": buy_code,
    "Sell Currency": sell_code,
    "$Profit": profit,
    "Profit %": profit_percent,
    "$/Pound": round(profit_per_pound, 1),
    "$/Item": round(profit_per_item, 1),
  }


def calculate_trade_options(start_market, end_market, player, island_groups):
  """Return all profitable single-product trades for a market pair."""
  options = []
  for product in start_market.products:
    metrics = calculate_trade_metrics(start_market, end_market, product, player, island_groups)
    if metrics and metrics["$Profit"] >= player.min_profit:
      options.append(metrics)
  return options


def generate_trade_routes(start_groups, end_groups, player, markets, island_groups):
  """Generate all profitable trade routes between selected island groups."""
  start_markets = [m for m in markets if island_groups.get_group(m.name) in start_groups]
  end_markets = [m for m in markets if island_groups.get_group(m.name) in end_groups]
  routes = []
  for start_market in start_markets:
    for end_market in end_markets:
      if start_market != end_market:
        routes.extend(calculate_trade_options(start_market, end_market, player, island_groups))
  return routes


def convert_numeric(value):
  """Convert formatted numeric string to float, falling back to original value."""
  try:
    return float(str(value).replace("$", "").replace(",", ""))
  except ValueError:
    return value


def _route_sort_key(route, column):
  mapping = {
    "From": route["Start Market"],
    "To": route["End Market"],
    "$Profit": convert_numeric(route["$Profit"]),
    "Profit %": convert_numeric(route["Profit %"]),
    "$/Pound": convert_numeric(route["$/Pound"]),
    "$/Item": convert_numeric(route["$/Item"]),
  }
  return mapping.get(column, 0)


def sort_trade_routes(routes, sort_state, single_sort=True):
  """Sort trade routes in place using single or two-pass stable sort."""
  if not single_sort:
    routes.sort(
      key=lambda r: _route_sort_key(r, sort_state["secondary_col"]),
      reverse=sort_state["secondary_reverse"],
    )
  routes.sort(
    key=lambda r: _route_sort_key(r, sort_state["primary_col"]),
    reverse=sort_state["primary_reverse"],
  )


def get_profit_tag(profit_percent, settings):
  """Return Treeview color tag name for a given profit percentage."""
  if not settings.get("colored_text", True):
    return "default"
  raw_blue = settings.get("blue_threshold", 100)
  raw_green = settings.get("green_threshold", 0)
  blue_threshold = max(raw_blue, raw_green)
  green_threshold = min(raw_blue, raw_green)
  if profit_percent > blue_threshold:
    return "high-profit"
  if profit_percent > green_threshold:
    return "profit"
  if profit_percent < 0:
    return "loss"
  return "neutral"


def summarize_best_deals(routes):
  """Return the best routes by total profit, percentage, and profit per pound."""
  if not routes:
    return None
  return {
    "profit": max(routes, key=lambda r: r["$Profit"]),
    "percent": max(routes, key=lambda r: r["Profit %"]),
    "pound": max(routes, key=lambda r: r["$/Pound"]),
  }
