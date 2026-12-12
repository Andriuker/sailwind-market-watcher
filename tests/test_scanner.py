import struct

import pytest

import memhack
from sailwind_watcher.config import CURRENCY_CROWNS, CURRENCY_LIONS, IslandGroups, Products
from sailwind_watcher.scanner import (
  LivePlayerAddresses,
  LivePlayerSnapshot,
  _find_save_container_arrays,
  _is_mono_array_of_len,
  _read_int4_dict,
  read_live_player_snapshot,
  scan_live_player_addresses,
  scan_markets,
  validate_live_snapshot,
  validate_markets,
)


class BufferMemory(memhack.MemoryAccess):
  def __init__(self, base_addr, size):
    self.base_addr = base_addr
    self.buf = bytearray(size)

  def _off(self, addr):
    off = addr - self.base_addr
    if off < 0 or off >= len(self.buf):
      raise OSError("out of bounds")
    return off

  def read_bytes(self, address, size):
    off = self._off(address)
    if off + size > len(self.buf):
      raise OSError("short read")
    return bytes(self.buf[off:off + size])

  def write_bytes(self, address, data, length=None):
    off = self._off(address)
    n = len(data) if length is None else length
    self.buf[off:off + n] = data[:n]
    return n

  def pattern_scan_all(self, pattern, return_multiple=False):
    return memhack._scan_regions(
      self.read_bytes,
      [(self.base_addr, self.base_addr + len(self.buf))],
      pattern,
      return_multiple,
    )


def _write_mono_string(mem, addr, text):
  encoded = text.encode("utf-16-le")
  mem.write_bytes(addr + 0x10, struct.pack("<I", len(text)))
  mem.write_bytes(addr + 0x14, encoded)


def test_scan_markets_reads_name_index_limit_region_and_supplies():
  base_mem = 0x20000
  mem = BufferMemory(base_mem, 0x2000)
  market_base = base_mem + 0x100
  port_ptr = base_mem + 0x300
  name_ptr = base_mem + 0x400
  prod_arr = base_mem + 0x500

  pat_bytes = (
    b"\x00\x00\x00\x00\x80\x3F\x00\x00\x00\x42\x00\x00\x00\x00"
    b"\x6F\x12\x83\x3A\x00\x00\x80\x3F"
  )
  mem.write_bytes(market_base + 0x4E, pat_bytes)
  mem.write_longlong(market_base + 0x38, port_ptr)
  mem.write_float(market_base + 0x4C, -5.0)
  mem.write_longlong(market_base + 0x20, prod_arr)

  mem.write_longlong(port_ptr + 0x18, name_ptr)
  mem.write_int(port_ptr + 0x58, 15)
  mem.write_int(port_ptr + 0x60, CURRENCY_CROWNS)
  _write_mono_string(mem, name_ptr, "Fort Aestrin")

  mem.write_float(prod_arr + 0x24, 12.5)
  mem.write_float(prod_arr + 0x28, -3.0)

  products = Products({"Salmon": [3, 23, 3.71], "Dates": [2, 4.6, 1.40]})
  groups = IslandGroups({"Aestrin (Group 2)": ["Fort Aestrin"]})
  markets = scan_markets(mem, products, groups)

  assert len(markets) == 1
  m = markets[0]
  assert m.name == "Fort Aestrin"
  assert m.index == 15
  assert m.limit == -5.0
  assert m.currency_index == CURRENCY_CROWNS
  assert m.get_product("Salmon").supply == pytest.approx(12.5)
  assert m.get_product("Dates").supply == pytest.approx(-3.0)


def test_scan_and_read_live_player_state():
  base_mem = 0x20000
  mem = BufferMemory(base_mem, 0x2000)
  cm_fields = base_mem + 0x100
  rates_arr = base_mem + 0x200
  gold_arr = base_mem + 0x300
  rep_arr = base_mem + 0x400
  save_container = base_mem + 0x500

  mem.write_longlong(cm_fields - 8, rates_arr)
  mem.write_bytes(cm_fields, struct.pack("<3f", 0.002, 0.03, 0.01))

  mem.write_int(rates_arr + 0x18, 4)
  mem.write_bytes(rates_arr + 0x20, struct.pack("<4f", 0.20, 2.20, 0.44, 0.005))

  mem.write_int(gold_arr + 0x18, 4)
  mem.write_bytes(gold_arr + 0x20, struct.pack("<4i", 9702, 19, 30934, 5))

  mem.write_int(rep_arr + 0x18, 4)
  mem.write_bytes(rep_arr + 0x20, struct.pack("<4i", 38133, 300, 1278, 0))

  mem.write_longlong(save_container - 8, gold_arr)
  mem.write_longlong(save_container, rates_arr)
  mem.write_longlong(save_container + 8, rep_arr)

  handles = scan_live_player_addresses(mem)
  assert handles is not None
  assert handles.rates_array_addr == rates_arr
  assert handles.gold_array_addr == gold_arr
  assert handles.reputation_array_addr == rep_arr

  snap = read_live_player_snapshot(mem, handles)
  assert snap.exchange_fee == pytest.approx(0.01)
  assert snap.raw_rates[CURRENCY_LIONS] == pytest.approx(0.20)
  assert snap.balances == {0: 9702, 1: 19, 2: 30934, 3: 5}
  assert snap.reputation_levels == {"Al'Ankh": 6, "Emerald Arch": 1, "Aestrin": 2}


def test_scanner_edge_cases():
  mem = BufferMemory(0x20000, 0x300)
  assert scan_live_player_addresses(mem) is None
  assert _is_mono_array_of_len(mem, 0x10000, 4) is False
  assert _is_mono_array_of_len(mem, 0x99999, 4) is False
  assert _read_int4_dict(mem, 0) == {0: 0, 1: 0, 2: 0, 3: 0}

  # SaveContainer with only gold_arr valid and rep_arr invalid returns (0, 0)
  rates_arr = 0x20100
  gold_arr = 0x20180
  mem.write_int(gold_arr + 0x18, 4)
  mem.write_longlong(0x20040, gold_arr)
  mem.write_longlong(0x20048, rates_arr)
  mem.write_longlong(0x20050, 0)
  assert _find_save_container_arrays(mem, rates_arr, 0x20200) == (0, 0)


def test_validate_markets_sanity_checks():
  from types import SimpleNamespace

  def _mkt(name="Gold Rock City", region=0, limit=1.0, supplies=(5.0, -2.0)):
    prods = [SimpleNamespace(supply=s) for s in supplies]
    return SimpleNamespace(name=name, currency_index=region, limit=limit, products=prods)

  valid = [_mkt("Gold Rock City"), _mkt("Al'Nilem", region=1, limit=-100.0, supplies=(-1000.0, 10000.0)), _mkt("Oasis", region=2, limit=1000.0)]
  assert validate_markets(valid, expected_count=3) == []

  assert any("expected 3" in i for i in validate_markets(valid[:2], expected_count=3))
  assert any("duplicate" in i for i in validate_markets([_mkt("A"), _mkt("A")], expected_count=2))
  assert validate_markets([_mkt(name="")], expected_count=1)
  assert validate_markets([_mkt(name="Unknown Market")], expected_count=1)
  assert validate_markets([_mkt(region=99)], expected_count=1)
  assert validate_markets([_mkt(limit=float("nan"))], expected_count=1)
  assert validate_markets([_mkt(limit=-100.1)], expected_count=1)
  assert validate_markets([_mkt(limit=1000.1)], expected_count=1)
  assert validate_markets([_mkt(supplies=(float("inf"),))], expected_count=1)
  assert validate_markets([_mkt(supplies=(-1000.1,))], expected_count=1)
  assert validate_markets([_mkt(supplies=(10000.1,))], expected_count=1)


def test_validate_live_snapshot_sanity_checks():
  base = LivePlayerSnapshot(
    raw_rates=(0.20, 2.20, 0.44, 0.005),
    exchange_fee=0.01,
    balances={0: 9702, 1: 19, 2: 30934, 3: 0},
    reputation_points={0: 38133, 1: 0, 2: 1278, 3: 0},
    reputation_levels={"Al'Ankh": 6, "Emerald Arch": 0, "Aestrin": 2},
  )
  assert validate_live_snapshot(base) == []

  # Boundary values allowed
  boundary = LivePlayerSnapshot(
    raw_rates=(0.001, 999.9, 1.0, 0.5),
    exchange_fee=0.0,
    balances={0: -10_000_000, 1: 1_000_000_000, 2: 0, 3: 0},
    reputation_points={0: -1_000_000, 1: 10_000_000, 2: 0, 3: 0},
    reputation_levels={},
  )
  assert validate_live_snapshot(boundary) == []
  boundary_fee = LivePlayerSnapshot(
    raw_rates=base.raw_rates, exchange_fee=0.5,
    balances=base.balances, reputation_points=base.reputation_points, reputation_levels={},
  )
  assert validate_live_snapshot(boundary_fee) == []

  bad_cases = [
    LivePlayerSnapshot((0.2, 2.0, 0.4), 0.01, base.balances, base.reputation_points, {}),
    LivePlayerSnapshot((0.0, 2.0, 0.4, 0.005), 0.01, base.balances, base.reputation_points, {}),
    LivePlayerSnapshot((1000.0, 2.0, 0.4, 0.005), 0.01, base.balances, base.reputation_points, {}),
    LivePlayerSnapshot((float("nan"), 2.0, 0.4, 0.005), 0.01, base.balances, base.reputation_points, {}),
    LivePlayerSnapshot(base.raw_rates, -0.01, base.balances, base.reputation_points, {}),
    LivePlayerSnapshot(base.raw_rates, 0.51, base.balances, base.reputation_points, {}),
    LivePlayerSnapshot(base.raw_rates, float("inf"), base.balances, base.reputation_points, {}),
    LivePlayerSnapshot(base.raw_rates, 0.01, {0: -10_000_001}, base.reputation_points, {}),
    LivePlayerSnapshot(base.raw_rates, 0.01, {0: 1_000_000_001}, base.reputation_points, {}),
    LivePlayerSnapshot(base.raw_rates, 0.01, base.balances, {0: -1_000_001}, {}),
    LivePlayerSnapshot(base.raw_rates, 0.01, base.balances, {0: 10_000_001}, {}),
  ]
  for snap in bad_cases:
    assert validate_live_snapshot(snap)
