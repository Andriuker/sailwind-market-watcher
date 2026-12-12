import struct
import sys
from pathlib import Path

import pytest

import memhack


class FakeMemory(memhack.MemoryAccess):
  def __init__(self, buf=None, modules=None):
    self.buf = bytearray(buf or b"\x00" * 256)
    self.modules = modules or {"game.exe": 0x1000}

  def read_bytes(self, address, size):
    if address < 0 or address + size > len(self.buf):
      raise OSError("out of bounds")
    return bytes(self.buf[address:address + size])

  def write_bytes(self, address, data, length=None):
    n = len(data) if length is None else length
    self.buf[address:address + n] = data[:n]
    return n

  def pattern_scan_all(self, pattern, return_multiple=False):
    return memhack._scan_regions(
      self.read_bytes, [(0, len(self.buf))], pattern, return_multiple
    )

  def module_base(self, module_name):
    if module_name not in self.modules:
      raise LookupError(module_name)
    return self.modules[module_name]


def test_encode_bytes_pattern_and_parse():
  pat = memhack.encode_bytes_pattern(b"\x01\xab\xff")
  assert pat == rb"\x01\xab\xff"
  raw, mask = memhack._parse_pattern(rb"\x01.A\xff")
  assert raw == b"\x01\x00A\xff"
  assert mask == b"\xff\x00\xff\xff"
  raw_s, mask_s = memhack._parse_pattern("\\x0a.")
  assert raw_s == b"\x0a\x00"
  assert mask_s == b"\xff\x00"


def test_parse_pattern_errors():
  with pytest.raises(ValueError, match="empty"):
    memhack._parse_pattern(b"")
  with pytest.raises(ValueError, match="Invalid"):
    memhack._parse_pattern(rb"\xZZ")


def test_anchor_and_scan_with_and_without_wildcards():
  mem = FakeMemory(b"\x00" * 10 + b"\xaa\x11\xbb\xcc" + b"\x00" * 5 + b"\xaa\x22\xbb\xcc")
  assert mem.pattern_scan_all(rb"\xaa.\xbb\xcc", return_multiple=False) == 10
  assert mem.pattern_scan_all(rb"\xaa.\xbb\xcc", return_multiple=True) == [10, 19]
  assert mem.pattern_scan_all(rb"....", return_multiple=False) == 0
  assert mem.pattern_scan_all(rb"\xfe\xed", return_multiple=False) is None


def test_scan_regions_handles_errors_and_overlap(monkeypatch):
  monkeypatch.setattr(memhack, "_CHUNK_SIZE", 6)
  buf = b"\x00\x00\x00\x00\xde\xad\xbe\xef\x00\x00"
  errors = []

  def reader(offset, size):
    if offset >= 100:
      raise OSError("unreadable")
    return buf[offset:offset + size]

  hits = memhack._scan_regions(
    reader,
    [(100, 110), (0, len(buf))],
    rb"\xde\xad\xbe\xef",
    return_multiple=True,
    on_error=lambda s, e, exc: errors.append((s, e)),
  )
  assert hits == [4]
  assert errors == [(100, 106)]


def test_typed_read_write_helpers():
  mem = FakeMemory()
  memhack.write_game_memory(mem, 0, "int", -42)
  assert memhack.read_game_memory(mem, 0, "int") == -42
  memhack.write_game_memory(mem, 8, "float", 3.5)
  assert memhack.read_game_memory(mem, 8, "float") == pytest.approx(3.5)
  memhack.write_game_memory(mem, 16, "long", 12345)
  assert memhack.read_game_memory(mem, 16, "long") == 12345
  memhack.write_game_memory(mem, 24, "long long", 1 << 40)
  assert memhack.read_game_memory(mem, 24, "long long") == (1 << 40)
  memhack.write_game_memory(mem, 32, "BE_float", 1.25)
  assert memhack.read_game_memory(mem, 32, "BE_float") == pytest.approx(1.25)
  memhack.write_game_memory(mem, 40, "BE_int", 999)
  assert memhack.read_game_memory(mem, 40, "BE_int") == 999
  assert memhack.read_game_memory(mem, 0, "bad") is None
  memhack.write_game_memory(mem, 0, "bad", 1)


def test_get_address_and_find_memory_address():
  buf = bytearray(64)
  struct.pack_into("<q", buf, 16, 32)
  mem = FakeMemory(buf, modules={"mod": 8})
  assert memhack.get_address(mem, ("mod", 8, [4])) == 36
  assert memhack.get_address(mem, ("missing", 0, [])) is None
  assert memhack.find_memory_address(mem, 32) == [16]


def test_linux_memory_access_and_find_wine_pid(tmp_path):
  p1 = tmp_path / "100"
  p1.mkdir()
  (p1 / "cmdline").write_bytes(b"wine\x00Sailwind.exe\x00")
  (p1 / "comm").write_text("wine")
  (p1 / "maps").write_text("0000-0010 r--p 0000 00:00 0 /usr/bin/wine\n")

  p2 = tmp_path / "200"
  p2.mkdir()
  (p2 / "cmdline").write_bytes(b"C:\\Sailwind.exe\x00")
  (p2 / "comm").write_text("Sailwind.exe")
  (p2 / "maps").write_text(
    "0000-0020 r-xp 0000 00:00 0 /games/Sailwind.exe\n"
    "0020-0030 ---p 0000 00:00 0 /games/other\n"
    "0030-0040 r--p 0000 00:00 0 [vvar]\n"
    "0040-0050 r--p 0000 00:00 0 /dev/zero\n"
    "0050-0060 r--p 0000 00:00 0 anon_inode:dmabuf\n"
  )
  (p2 / "mem").write_bytes(b"\x00" * 8 + b"\x12\x34\x56\x78" + b"\x00" * 20)

  assert memhack.find_wine_pid("Sailwind.exe", proc_root=tmp_path) == 200
  lma = memhack.LinuxMemoryAccess("Sailwind.exe", proc_root=tmp_path)
  assert lma.pid == 200
  assert lma.module_base("Sailwind.exe") == 0
  assert lma.read_bytes(8, 4) == b"\x12\x34\x56\x78"
  assert lma.pattern_scan_all(rb"\x12\x34\x56\x78") == 8
  with pytest.raises(PermissionError):
    lma.write_bytes(0, b"\x00")
  with pytest.raises(ValueError):
    lma.read_bytes(-1, 4)
  with pytest.raises(LookupError):
    lma.module_base("missing.dll")
  with pytest.raises(ProcessLookupError):
    memhack.find_wine_pid("NotRunning.exe", proc_root=tmp_path)


def test_win_region_readable_and_create_memory_access(monkeypatch):
  assert memhack._is_win_region_readable(0x1000, 0x04) is True
  assert memhack._is_win_region_readable(0x2000, 0x04) is False
  assert memhack._is_win_region_readable(0x1000, 0x104) is False
  assert memhack._is_win_region_readable(0x1000, 0x01) is False
  assert memhack._is_skipped_linux_path("[vvar]") is True
  assert memhack._is_skipped_linux_path("/dev/null") is True
  assert memhack._is_skipped_linux_path("anon_inode:sync") is True
  assert memhack._is_skipped_linux_path("/usr/lib/foo.so") is False
  needle, bstart, blen = memhack._prepare_pattern_anchor(b"\x00\xaa\xbb\x00\xcc", b"\x00\xff\xff\x00\xff")
  assert (needle, bstart, blen) == (b"\xaa\xbb", 1, 2)
  assert memhack._matches_at(b"\xaa\xbb", -1, b"\xaa", b"\xff") is False
  assert memhack._matches_at(b"\xaa\xbb", 2, b"\xaa", b"\xff") is False
  monkeypatch.setattr(sys, "platform", "darwin")
  with pytest.raises(RuntimeError, match="Unsupported platform"):
    memhack.create_memory_access("Sailwind.exe")
