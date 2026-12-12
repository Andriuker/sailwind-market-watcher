"""Circular trade route planner, route geometry checks, and live leg refresh."""

from dataclasses import dataclass
import math

from sailwind_watcher.trading import calculate_trade_metrics, calculate_trade_options

_TOLERANCE = 1e-9
_PASS_POINT_TOLERANCE = 0.02
_BEAM_WIDTH = 40


@dataclass
class CircularRoute:
  """A circular route whose cargo is sold before the next leg."""

  markets: list
  legs: list
  total_profit: float
  ending_principal: float
  city_limit: int = None
  distance_travelled: float = 0.0
  backtracking_distance: float = 0.0
  winding_direction: int = 0


def map_distance(start_market, end_market, island_groups):
  """Euclidean coordinate distance between two markets."""
  start = island_groups.get_coordinates(start_market.name)
  end = island_groups.get_coordinates(end_market.name)
  if not start or not end:
    return float("inf")
  return math.hypot(start[0] - end[0], start[1] - end[1])


def _cross_product(first, second, third):
  return (
    (second[0] - first[0]) * (third[1] - first[1])
    - (second[1] - first[1]) * (third[0] - first[0])
  )


def _on_segment(first, point, second):
  return (
    min(first[0], second[0]) - _TOLERANCE <= point[0] <= max(first[0], second[0]) + _TOLERANCE
    and min(first[1], second[1]) - _TOLERANCE <= point[1] <= max(first[1], second[1]) + _TOLERANCE
  )


def segments_intersect(first_start, first_end, second_start, second_end):
  """Return True if two line segments intersect or touch."""
  t1 = _cross_product(first_start, first_end, second_start)
  t2 = _cross_product(first_start, first_end, second_end)
  t3 = _cross_product(second_start, second_end, first_start)
  t4 = _cross_product(second_start, second_end, first_end)
  collinear_hits = (
    (t1, first_start, second_start, first_end),
    (t2, first_start, second_end, first_end),
    (t3, second_start, first_start, second_end),
    (t4, second_start, first_end, second_end),
  )
  if any(abs(turn) <= _TOLERANCE and _on_segment(a, pt, b) for turn, a, pt, b in collinear_hits):
    return True
  return (t1 > 0) != (t2 > 0) and (t3 > 0) != (t4 > 0)


def segment_passes_point(segment_start, segment_end, point, tolerance=_PASS_POINT_TOLERANCE):
  """Return True if a segment passes within tolerance of an interior point."""
  dx = segment_end[0] - segment_start[0]
  dy = segment_end[1] - segment_start[1]
  len_sq = dx * dx + dy * dy
  if len_sq == 0:
    return False
  projection = ((point[0] - segment_start[0]) * dx + (point[1] - segment_start[1]) * dy) / len_sq
  if projection <= 0 or projection >= 1:
    return False
  closest_x = segment_start[0] + projection * dx
  closest_y = segment_start[1] + projection * dy
  return math.hypot(point[0] - closest_x, point[1] - closest_y) <= tolerance


def _edge_collides(start_pt, end_pt, segments, interior_points):
  if any(segments_intersect(start_pt, end_pt, s, e) for s, e in segments):
    return True
  return any(segment_passes_point(start_pt, end_pt, pt) for pt in interior_points)


def has_clean_geometry(route, candidate, island_groups):
  """Check that adding candidate keeps the route non-self-intersecting."""
  points = [island_groups.get_coordinates(m.name) for m in route.markets + [candidate]]
  if any(pt is None for pt in points):
    return False
  existing_segments = list(zip(points[:-2], points[1:-1]))
  if _edge_collides(points[-2], points[-1], existing_segments[:-1], points[:-2]):
    return False
  closing_segments = list(zip(points[:-1], points[1:]))
  check_closing = closing_segments[1:-1] if len(closing_segments) > 2 else []
  return not _edge_collides(points[-1], points[0], check_closing, points[1:-1])


def can_close_route(route, island_groups):
  """Check that closing the route back to origin has no self-intersections."""
  points = [island_groups.get_coordinates(m.name) for m in route.markets]
  if any(pt is None for pt in points):
    return False
  segments = list(zip(points[:-1], points[1:]))[1:-1]
  return not _edge_collides(points[-1], points[0], segments, points[1:-1])


def _polar_angle(origin, market, island_groups):
  p0 = island_groups.get_coordinates(origin.name)
  p1 = island_groups.get_coordinates(market.name)
  if not p0 or not p1:
    return None
  return math.atan2(p1[1] - p0[1], p1[0] - p0[0])


def _route_winding_direction(route, origin, candidate, island_groups):
  if len(route.markets) < 2:
    return 0
  prev_angle = _polar_angle(origin, route.markets[-1], island_groups)
  cand_angle = _polar_angle(origin, candidate, island_groups)
  if prev_angle is None or cand_angle is None:
    return 0
  delta = (cand_angle - prev_angle + math.pi) % (2 * math.pi) - math.pi
  if abs(delta) < 0.03:
    return route.winding_direction
  return 1 if delta > 0 else -1


def _route_group_order(origin, start_groups, end_groups, island_groups):
  origin_group = island_groups.get_group(origin.name)
  ordered = [origin_group]
  ordered.extend(g for g in list(start_groups) + list(end_groups) if g not in ordered)
  return ordered


def _best_option_for_pair(start_market, end_market, player, island_groups, minimum_profit):
  options = [
    opt for opt in calculate_trade_options(start_market, end_market, player, island_groups)
    if opt["$Profit"] >= minimum_profit
  ]
  return max(options, key=lambda opt: opt["$Profit"], default=None)


def _filter_viable_candidates(state, origin, group_markets, player, island_groups, minimum_profit):
  viable = []
  for market in group_markets:
    best = _best_option_for_pair(state.markets[-1], market, player, island_groups, minimum_profit)
    if best is None:
      continue
    if not has_clean_geometry(state, market, island_groups):
      continue
    direction = _route_winding_direction(state, origin, market, island_groups)
    if state.winding_direction and direction and direction != state.winding_direction:
      continue
    viable.append((market, best, direction))
  return sorted(
    viable,
    key=lambda cand: (
      map_distance(state.markets[-1], cand[0], island_groups)
      + abs(cand[2] - state.winding_direction) * 0.25,
      -cand[1]["$Profit"],
    ),
  )


def _route_candidates(state, origin, start_groups, end_groups, markets, player, island_groups, minimum_profit):
  visited = {m.name for m in state.markets}
  allowed_groups = set(start_groups) | set(end_groups)
  grouped = {}
  for market in markets:
    if market.name in visited or market.name == origin.name:
      continue
    group = island_groups.get_group(market.name)
    if group in allowed_groups:
      grouped.setdefault(group, []).append(market)
  for group in _route_group_order(origin, start_groups, end_groups, island_groups):
    candidates = _filter_viable_candidates(
      state, origin, grouped.get(group, []), player, island_groups, minimum_profit
    )
    if candidates:
      return candidates
  return []


def _next_leg_principal(principal, leg, start_market, end_market, player):
  if not player.use_live_currency or start_market.currency_index == end_market.currency_index:
    return principal + leg["$Profit"]
  remaining = max(0, principal - leg["$_Buy"])
  converted_rem = math.floor(
    player.currency_state.convert(
      remaining, start_market.currency_index, end_market.currency_index, include_fee=True,
    )
  )
  return converted_rem + leg["$_Sell"]


def _profit_in_origin_currency(profit, from_currency, origin_currency, player):
  if not player.use_live_currency or from_currency == origin_currency:
    return profit
  return math.floor(
    player.currency_state.convert(profit, from_currency, origin_currency, include_fee=False)
  )


def _build_initial_routes(origin, eligible_markets, city_limit, player, island_groups):
  routes = []
  start_principal = player.principal_for(origin.currency_index)
  initial_player = player.clone_with_principal(start_principal, origin.currency_index)
  for market in eligible_markets:
    if market.name == origin.name:
      continue
    best = _best_option_for_pair(origin, market, initial_player, island_groups, player.min_profit)
    if best is not None:
      routes.append(CircularRoute(
        markets=[origin, market],
        legs=[best],
        total_profit=best["$Profit"],
        ending_principal=_next_leg_principal(start_principal, best, origin, market, initial_player),
        city_limit=city_limit,
        distance_travelled=map_distance(origin, market, island_groups),
      ))
  return routes


def _expand_routes(active_routes, origin, start_groups, end_groups, eligible_markets, city_limit, player, island_groups):
  finished = []
  while active_routes:
    next_routes = []
    for route in active_routes:
      finished.append(route)
      if city_limit is not None and len(route.markets) >= city_limit:
        continue
      last_market = route.markets[-1]
      current_player = player.clone_with_principal(route.ending_principal, last_market.currency_index)
      profit_floor = max(player.min_profit, route.legs[-1]["$Profit"] * 0.1)
      candidates = _route_candidates(
        route, origin, start_groups, end_groups, eligible_markets,
        current_player, island_groups, profit_floor,
      )
      for market, option, winding in candidates:
        leg_profit = _profit_in_origin_currency(
          option["$Profit"], last_market.currency_index, origin.currency_index, player,
        )
        next_routes.append(CircularRoute(
          markets=route.markets + [market],
          legs=route.legs + [option],
          total_profit=route.total_profit + leg_profit,
          ending_principal=_next_leg_principal(
            route.ending_principal, option, last_market, market, current_player,
          ),
          city_limit=city_limit,
          distance_travelled=route.distance_travelled + map_distance(last_market, market, island_groups),
          backtracking_distance=route.backtracking_distance,
          winding_direction=winding or route.winding_direction,
        ))
    active_routes = sorted(
      next_routes,
      key=lambda r: (r.total_profit / max(r.distance_travelled, 1), r.total_profit, -r.backtracking_distance),
      reverse=True,
    )[:_BEAM_WIDTH]
  return finished


def _close_and_deduplicate_routes(finished_routes, origin, player, island_groups):
  best_by_sequence = {}
  origin_code = player.currency_state.code_for(origin.currency_index)
  for route in finished_routes:
    if not can_close_route(route, island_groups):
      continue
    last_market = route.markets[-1]
    final_player = player.clone_with_principal(route.ending_principal, last_market.currency_index)
    return_opt = _best_option_for_pair(last_market, origin, final_player, island_groups, player.min_profit)
    if return_opt is None:
      continue
    total_distance = route.distance_travelled + map_distance(last_market, origin, island_groups)
    return_profit = _profit_in_origin_currency(
      return_opt["$Profit"], last_market.currency_index, origin.currency_index, player,
    )
    total_profit = route.total_profit + return_profit
    seq = tuple(m.name for m in route.markets)
    route_data = {
      "Route": "Route",
      "Origin": origin.name,
      "Destination": last_market.name,
      "Cities": len(route.markets),
      "Legs": route.legs + [return_opt],
      "Currency": origin_code,
      "$Profit": total_profit,
      "$Return": return_profit,
      "Products": len(route.legs) + 1,
      "Distance": round(total_distance, 2),
      "Profit/Distance": round(total_profit / max(total_distance, 1), 2),
    }
    if seq not in best_by_sequence or total_profit > best_by_sequence[seq]["$Profit"]:
      best_by_sequence[seq] = route_data
  return sorted(
    best_by_sequence.values(),
    key=lambda r: (r["Profit/Distance"], r["$Profit"]),
    reverse=True,
  )


def generate_circular_routes(
    start_groups, end_groups, origin_name, city_limit, player, markets, island_groups,
    cargo_transport_only=False,
):
  """Find coherent circular routes starting and ending at origin_name."""
  origin = next((m for m in markets if m.name == origin_name), None)
  if origin is None or island_groups.get_group(origin.name) not in start_groups:
    return []
  if cargo_transport_only and not island_groups.has_cargo_transport(origin.name):
    return []
  eligible_groups = set(start_groups) | set(end_groups)
  eligible_markets = [
    m for m in markets
    if island_groups.get_group(m.name) in eligible_groups
    and (not cargo_transport_only or island_groups.has_cargo_transport(m.name))
  ]
  initial = _build_initial_routes(origin, eligible_markets, city_limit, player, island_groups)
  finished = _expand_routes(
    initial, origin, start_groups, end_groups, eligible_markets, city_limit, player, island_groups
  )
  return _close_and_deduplicate_routes(finished, origin, player, island_groups)


def circular_sort_value(route, column):
  """Return numeric sort value for a circular route summary column."""
  return {
    "Cities": route["Cities"],
    "$Profit": route["$Profit"],
    "$Return": route["$Return"],
    "Distance": route["Distance"],
    "Profit/Distance": route["Profit/Distance"],
  }.get(column, 0)


def sort_circular_routes(routes, sort_state):
  """Sort circular route summaries in place."""
  routes.sort(
    key=lambda route: circular_sort_value(route, sort_state["column"]),
    reverse=sort_state["reverse"],
  )


def _refresh_single_leg(leg, target_name, market_by_name, principal, player, island_groups, auto_update_best):
  start = market_by_name.get(leg["Start Market"])
  end = market_by_name.get(leg["End Market"])
  if not start or not end:
    return None
  cur_player = player.clone_with_principal(principal, start.currency_index)
  if auto_update_best:
    return _best_option_for_pair(start, end, cur_player, island_groups, player.min_profit)
  prod = start.get_product(target_name)
  return calculate_trade_metrics(start, end, prod, cur_player, island_groups) if prod else None


def refresh_circular_route(route, initial_products, market_by_name, player, island_groups, auto_update_best=True):
  """Recalculate all legs of a rendered circular route; return True if stale."""
  origin_market = market_by_name.get(route["Origin"])
  origin_currency = origin_market.currency_index if origin_market else 0
  principal = player.principal_for(origin_currency) if origin_market else player.principal
  updated_legs = []
  leg_profits = []
  stale = False
  for idx, leg in enumerate(route["Legs"]):
    target = initial_products[idx] if idx < len(initial_products) else leg["Product"]
    start = market_by_name.get(leg["Start Market"])
    end = market_by_name.get(leg["End Market"])
    updated = _refresh_single_leg(
      leg, target, market_by_name, principal, player, island_groups, auto_update_best
    )
    if updated is None:
      stale = True
      updated_legs.append(leg)
      leg_profits.append(leg["$Profit"])
    else:
      updated_legs.append(updated)
      leg_profits.append(_profit_in_origin_currency(
        updated["$Profit"], start.currency_index, origin_currency, player,
      ))
      principal = _next_leg_principal(principal, updated, start, end, player)
  route["Legs"] = updated_legs
  route["Currency"] = player.currency_state.code_for(origin_currency)
  route["$Profit"] = sum(leg_profits)
  route["$Return"] = leg_profits[-1] if leg_profits else 0
  route["Profit/Distance"] = round(route["$Profit"] / max(route["Distance"], 1), 2)
  return stale
