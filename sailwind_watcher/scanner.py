"""Live Sailwind process memory scanners for markets and player state."""

from dataclasses import dataclass
import math
import struct

from memhack import encode_bytes_pattern, read_game_memory
from sailwind_watcher.config import (
  CURRENCY_CROWNS,
  CURRENCY_DRAGONS,
  CURRENCY_GOLD,
  CURRENCY_LIONS,
  reputation_to_level,
)
from sailwind_watcher.models import Market, Product

MARKET_PATTERN = (
  rb"..\x00\x00\x80\x3F\x00\x00.\x42.\x00\x00\x00\x6F\x12\x83\x3A\x00\x00\x80\x3F"
)
EXPECTED_MARKET_COUNT = 32
TESTED_SAILWIND_VERSION = "1.0.2"

# CurrencyMarket constant float fields: changeFactor=0.002, dailyChangeFactor=0.03, exchangeFee=0.01
CURRENCY_MARKET_PATTERN = encode_bytes_pattern(struct.pack("<3f", 0.002, 0.03, 0.01))

_VALID_PORT_REGIONS = {CURRENCY_LIONS, CURRENCY_DRAGONS, CURRENCY_CROWNS}


@dataclass
class LivePlayerAddresses:
  """Discovered Mono heap addresses for O(1) live refreshes."""

  rates_array_addr: int
  exchange_fee_addr: int
  gold_array_addr: int = 0
  reputation_array_addr: int = 0


@dataclass
class LivePlayerSnapshot:
  """Point-in-time player currencies, exchange rates, and guild reputations."""

  raw_rates: tuple
  exchange_fee: float
  balances: dict
  reputation_points: dict
  reputation_levels: dict


def read_mono_string(pm, string_ptr):
  """Read a UTF-16 Mono string object given its pointer."""
  length = struct.unpack("<I", pm.read_bytes(string_ptr + 0x10, 4))[0]
  raw = pm.read_bytes(string_ptr + 0x14, length * 2)
  return raw[::2][:length].decode("utf-8", errors="ignore")


def _read_market_name(pm, port_ptr):
  try:
    name_ptr = pm.read_longlong(port_ptr + 0x18)
    return read_mono_string(pm, name_ptr)
  except Exception:
    return "Unknown Market"


def _read_market_currency(pm, port_ptr, name, island_groups):
  try:
    region = read_game_memory(pm, port_ptr + 0x60, "int")
    if region in _VALID_PORT_REGIONS:
      return region
  except Exception:
    pass
  return island_groups.get_currency_index(name)


def build_market_from_memory(pm, base, products, island_groups):
  """Construct a Market instance from a discovered IslandMarket base address."""
  port_ptr = pm.read_longlong(base + 0x38)
  name = _read_market_name(pm, port_ptr)
  index = read_game_memory(pm, port_ptr + 0x58, "int")
  limit = read_game_memory(pm, base + 0x4C, "float")
  currency_index = _read_market_currency(pm, port_ptr, name, island_groups)
  products_ptr = pm.read_longlong(base + 0x20)
  base_addr = products_ptr + 0x24
  items = [
    Product(prod_name, base_addr + i * 4, pm, limit, name, products.data[prod_name])
    for i, prod_name in enumerate(products.names)
  ]
  return Market(
    name=name,
    index=index,
    limit=limit,
    products=items,
    currency_index=currency_index,
    base=base,
  )


def scan_markets(pm, products, island_groups):
  """Scan process memory for all 32 IslandMarket objects."""
  addresses = pm.pattern_scan_all(MARKET_PATTERN, return_multiple=True) or []
  return [
    build_market_from_memory(pm, addr - 0x4E, products, island_groups)
    for addr in addresses
  ]


def _is_mono_array_of_len(pm, addr, expected_len):
  if addr <= 0x10000:
    return False
  try:
    return pm.read_int(addr + 0x18) == expected_len
  except Exception:
    return False


def _find_save_container_arrays(pm, rates_array_addr, rates_field_addr):
  """Locate playerCurrency and playerReputation arrays via SaveContainer reference."""
  ptr_pattern = encode_bytes_pattern(struct.pack("<Q", rates_array_addr))
  candidates = pm.pattern_scan_all(ptr_pattern, return_multiple=True) or []
  for candidate in candidates:
    if candidate == rates_field_addr:
      continue
    try:
      gold_arr = pm.read_longlong(candidate - 8)
      rep_arr = pm.read_longlong(candidate + 8)
    except Exception:
      continue
    if _is_mono_array_of_len(pm, gold_arr, 4) and _is_mono_array_of_len(pm, rep_arr, 4):
      return gold_arr, rep_arr
  return 0, 0


def scan_live_player_addresses(pm):
  """Discover CurrencyMarket, PlayerGold.currency, and PlayerReputation.reputation."""
  hit = pm.pattern_scan_all(CURRENCY_MARKET_PATTERN, return_multiple=False)
  if hit is None:
    return None
  rates_field_addr = hit - 8
  rates_array_addr = pm.read_longlong(rates_field_addr)
  if not _is_mono_array_of_len(pm, rates_array_addr, 4):
    return None
  gold_arr, rep_arr = _find_save_container_arrays(pm, rates_array_addr, rates_field_addr)
  return LivePlayerAddresses(
    rates_array_addr=rates_array_addr,
    exchange_fee_addr=hit + 8,
    gold_array_addr=gold_arr,
    reputation_array_addr=rep_arr,
  )


def _read_int4_dict(pm, array_addr):
  if not array_addr:
    return {0: 0, 1: 0, 2: 0, 3: 0}
  vals = struct.unpack("<4i", pm.read_bytes(array_addr + 0x20, 16))
  return {idx: val for idx, val in enumerate(vals)}


def read_live_player_snapshot(pm, handles):
  """Read live rates, balances, and guild reputation from discovered addresses."""
  raw_rates = struct.unpack("<4f", pm.read_bytes(handles.rates_array_addr + 0x20, 16))
  exchange_fee = pm.read_float(handles.exchange_fee_addr)
  balances = _read_int4_dict(pm, handles.gold_array_addr)
  rep_points = _read_int4_dict(pm, handles.reputation_array_addr)
  rep_levels = {
    "Al'Ankh": reputation_to_level(rep_points.get(CURRENCY_LIONS, 0)),
    "Emerald Arch": reputation_to_level(rep_points.get(CURRENCY_DRAGONS, 0)),
    "Aestrin": reputation_to_level(rep_points.get(CURRENCY_CROWNS, 0)),
  }
  return LivePlayerSnapshot(
    raw_rates=raw_rates,
    exchange_fee=exchange_fee,
    balances=balances,
    reputation_points=rep_points,
    reputation_levels=rep_levels,
  )


def _has_valid_market_values(market):
  if not market.name or market.name == "Unknown Market":
    return False
  if market.currency_index not in _VALID_PORT_REGIONS:
    return False
  if not math.isfinite(market.limit) or not (-100.0 <= market.limit <= 1000.0):
    return False
  return all(
    math.isfinite(p.supply) and -1000.0 <= p.supply <= 10000.0
    for p in market.products
  )


def validate_markets(markets, expected_count=EXPECTED_MARKET_COUNT):
  """Return a list of sanity-check issues for scanned markets (empty when valid)."""
  issues = []
  if len(markets) != expected_count:
    issues.append(f"expected {expected_count} markets, got {len(markets)}")
  names = [m.name for m in markets]
  if len(set(names)) != len(names):
    issues.append("duplicate market names detected")
  if any(not _has_valid_market_values(m) for m in markets):
    issues.append("out-of-range market fields or supplies")
  return issues


def _values_in_range(mapping, low, high):
  return all(low <= val <= high for val in mapping.values())


def validate_live_snapshot(snapshot):
  """Return a list of sanity-check issues for live currency/guild snapshot."""
  issues = []
  rates_ok = len(snapshot.raw_rates) == 4 and all(
    math.isfinite(r) and 0.0 < r < 1000.0 for r in snapshot.raw_rates
  )
  if not rates_ok:
    issues.append("invalid exchange rates")
  if not math.isfinite(snapshot.exchange_fee) or not (0.0 <= snapshot.exchange_fee <= 0.5):
    issues.append("invalid exchange fee")
  if not _values_in_range(snapshot.balances, -10_000_000, 1_000_000_000):
    issues.append("out-of-range player balances")
  if not _values_in_range(snapshot.reputation_points, -1_000_000, 10_000_000):
    issues.append("out-of-range guild reputation")
  return issues
