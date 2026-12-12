import math

import pytest

from sailwind_watcher.circular import (
  CircularRoute,
  _cross_product,
  _on_segment,
  _polar_angle,
  _route_winding_direction,
  can_close_route,
  circular_sort_value,
  generate_circular_routes,
  has_clean_geometry,
  map_distance,
  refresh_circular_route,
  segment_passes_point,
  segments_intersect,
)
from sailwind_watcher.config import CURRENCY_LIONS, IslandGroups
from sailwind_watcher.models import Market, Player, Product


class _Mem:
  def __init__(self, vals):
    self.vals = vals

  def read_float(self, addr):
    return self.vals[addr]


def _mk(name, salmon, spices, limit=1.0):
  specs = {"Salmon": [3, 23, 3.71], "Spices": [4, 40, 6.66]}
  mem = _Mem({0: salmon, 1: spices})
  prods = [Product(k, i, mem, limit, name, specs[k]) for i, k in enumerate(specs)]
  m = Market(name, 0, limit, prods, currency_index=CURRENCY_LIONS)
  m.update_products(40.0)
  return m


def test_cross_product_and_on_segment_and_intersections():
  assert _cross_product((0, 0), (1, 0), (1, 2)) == 2
  assert _cross_product((0, 0), (1, 0), (1, -2)) == -2
  assert _on_segment((0, 0), (1, 0), (2, 0)) is True
  assert _on_segment((0, 0), (3, 0), (2, 0)) is False
  assert _on_segment((0, 0), (0, 1), (0, 2)) is True
  assert _on_segment((0, 0), (0, -1), (0, 2)) is False

  # Proper intersection, parallel, T-junction, disjoint collinear
  assert segments_intersect((0, 0), (4, 4), (0, 4), (4, 0)) is True
  assert segments_intersect((0, 0), (4, 0), (0, 1), (4, 1)) is False
  assert segments_intersect((0, 0), (4, 0), (2, 0), (2, 3)) is True
  assert segments_intersect((0, 0), (1, 0), (2, 0), (3, 0)) is False


def test_segment_passes_point_boundaries():
  assert segment_passes_point((0, 0), (2, 0), (1, 0.015), tolerance=0.02) is True
  assert segment_passes_point((0, 0), (2, 0), (1, 0.025), tolerance=0.02) is False
  assert segment_passes_point((0, 0), (2, 0), (0, 0), tolerance=0.02) is False
  assert segment_passes_point((0, 0), (2, 0), (2, 0), tolerance=0.02) is False
  assert segment_passes_point((0, 0), (0, 4), (0.01, 2), tolerance=0.02) is True
  assert segment_passes_point((0, 0), (0, 4), (0.05, 2), tolerance=0.02) is False


def test_has_clean_geometry_and_can_close_route_bowtie_and_square():
  groups = IslandGroups(
    groups={"G1": ["A", "B", "C", "D", "E", "Missing"]},
    coordinates={
      "A": {"longitude": 0.0, "latitude": 0.0},
      "B": {"longitude": 2.0, "latitude": 0.0},
      "C": {"longitude": 2.0, "latitude": 2.0},
      "D": {"longitude": 0.0, "latitude": 2.0},
      "E": {"longitude": 1.0, "latitude": 0.005},
    },
  )
  a, b, c, d, e, missing = (_mk(n, 5.0, 5.0) for n in ("A", "B", "C", "D", "E", "Missing"))
  assert map_distance(a, b, groups) == pytest.approx(2.0)
  assert map_distance(a, c, groups) == pytest.approx(math.hypot(2.0, 2.0))
  assert map_distance(a, missing, groups) == float("inf")

  # Clean square A -> B -> C -> D
  r_abc = CircularRoute([a, b, c], [], 100, 1000)
  assert has_clean_geometry(r_abc, d, groups) is True
  assert can_close_route(CircularRoute([a, b, c, d], [], 100, 1000), groups) is True

  # Bow-tie A -> C -> B -> D (edge B->D crosses A->C)
  r_acb = CircularRoute([a, c, b], [], 100, 1000)
  assert has_clean_geometry(r_acb, d, groups) is False
  # Closing edge C->A crosses interior edge B->D
  assert can_close_route(CircularRoute([a, b, d, c], [], 100, 1000), groups) is False

  # Segment A->B passes right over E
  r_ae = CircularRoute([a, e, c], [], 100, 1000)
  assert has_clean_geometry(r_ae, b, groups) is False

  # Missing coordinates
  assert has_clean_geometry(r_abc, missing, groups) is False
  assert can_close_route(CircularRoute([a, b, missing], [], 100, 1000), groups) is False

  # Polar angle and winding direction
  assert _polar_angle(a, b, groups) == pytest.approx(0.0)
  assert _polar_angle(a, missing, groups) is None
  assert _route_winding_direction(CircularRoute([a], [], 0, 0), a, b, groups) == 0
  assert _route_winding_direction(CircularRoute([a, b], [], 0, 0), a, c, groups) == 1
  assert _route_winding_direction(CircularRoute([a, d], [], 0, 0), a, b, groups) == -1


def test_circular_route_generation_and_metrics():
  groups = IslandGroups(
    groups={"G1": ["A", "B", "C"]},
    cargo_transport_markets=["A", "B"],
    coordinates={
      "A": {"longitude": 0.0, "latitude": 0.0},
      "B": {"longitude": 3.0, "latitude": 0.0},
      "C": {"longitude": 3.0, "latitude": 4.0},
    },
  )
  a = _mk("A", 25.0, -10.0)
  b = _mk("B", -10.0, 25.0)
  c = _mk("C", 20.0, -10.0)
  player = Player({"principal": 10000, "mass_limit": 4000, "volume_limit": 120, "min_profit": 1})

  # Origin not in start groups or missing
  assert generate_circular_routes(["G2"], ["G1"], "A", 3, player, [a, b, c], groups) == []
  assert generate_circular_routes(["G1"], ["G1"], "Nope", 3, player, [a, b, c], groups) == []
  assert generate_circular_routes(["G1"], ["G1"], "C", 3, player, [a, b, c], groups, cargo_transport_only=True) == []

  routes = generate_circular_routes(["G1"], ["G1"], "A", 3, player, [a, b, c], groups)
  assert len(routes) >= 1
  r = routes[0]
  assert r["$Profit"] == sum(leg["$Profit"] for leg in r["Legs"])
  assert r["$Return"] == r["Legs"][-1]["$Profit"]
  assert r["Profit/Distance"] == round(r["$Profit"] / max(r["Distance"], 1), 2)
  assert circular_sort_value(r, "Cities") == r["Cities"]
  assert circular_sort_value(r, "Unknown") == 0

  # Missing market during refresh marks stale
  stale = refresh_circular_route(r, [], {"A": a}, player, groups, auto_update_best=True)
  assert stale is True
