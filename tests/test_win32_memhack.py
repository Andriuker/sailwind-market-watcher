import ctypes
import sys
import types

import pytest

import memhack


class _FakeFn:
  def __init__(self, impl):
    self.impl = impl
    self.argtypes = None
    self.restype = None

  def __call__(self, *args):
    return self.impl(*args)


def _make_fake_kernel32(memory_buf, proc_names, mod_entries, open_fail_first=False):
  open_calls = {"n": 0}
  proc_iter = {"idx": 0}
  mod_iter = {"idx": 0}

  def open_proc(access, _inherit, pid):
    open_calls["n"] += 1
    if open_fail_first and open_calls["n"] == 1:
      return 0
    return 100 + pid

  def snap(flags, _pid):
    if flags == 0x00000002:
      proc_iter["idx"] = 0
      return 11
    mod_iter["idx"] = 0
    return 22

  def proc_first(_h, ptr):
    if not proc_names:
      return False
    entry = ptr._obj
    entry.szExeFile = proc_names[0][0]
    entry.th32ProcessID = proc_names[0][1]
    proc_iter["idx"] = 1
    return True

  def proc_next(_h, ptr):
    i = proc_iter["idx"]
    if i >= len(proc_names):
      return False
    entry = ptr._obj
    entry.szExeFile = proc_names[i][0]
    entry.th32ProcessID = proc_names[i][1]
    proc_iter["idx"] = i + 1
    return True

  def mod_first(_h, ptr):
    if not mod_entries:
      return False
    entry = ptr._obj
    entry.szModule = mod_entries[0][0]
    entry.modBaseAddr = mod_entries[0][1]
    mod_iter["idx"] = 1
    return True

  def mod_next(_h, ptr):
    i = mod_iter["idx"]
    if i >= len(mod_entries):
      return False
    entry = ptr._obj
    entry.szModule = mod_entries[i][0]
    entry.modBaseAddr = mod_entries[i][1]
    mod_iter["idx"] = i + 1
    return True

  def read_mem(_h, addr, buf, size, out_read):
    off = (addr.value or 0) if hasattr(addr, "value") else addr
    if off < 0 or off + size > len(memory_buf):
      return False
    ctypes.memmove(buf, bytes(memory_buf[off:off + size]), size)
    out_read._obj.value = size
    return True

  def write_mem(_h, addr, data, size, out_written):
    off = (addr.value or 0) if hasattr(addr, "value") else addr
    if off < 0 or off + size > len(memory_buf):
      return False
    memory_buf[off:off + size] = data[:size]
    out_written._obj.value = size
    return True

  def vq(_h, addr, mbi_ptr, _sz):
    off = (addr.value or 0) if hasattr(addr, "value") else (addr or 0)
    if off >= len(memory_buf):
      return 0
    mbi = mbi_ptr._obj
    mbi.BaseAddress = 0
    mbi.RegionSize = len(memory_buf)
    mbi.State = 0x1000
    mbi.Protect = 0x04
    return 48

  return types.SimpleNamespace(
    OpenProcess=_FakeFn(open_proc),
    CloseHandle=_FakeFn(lambda _h: True),
    ReadProcessMemory=_FakeFn(read_mem),
    WriteProcessMemory=_FakeFn(write_mem),
    VirtualQueryEx=_FakeFn(vq),
    CreateToolhelp32Snapshot=_FakeFn(snap),
    Process32First=_FakeFn(proc_first),
    Process32Next=_FakeFn(proc_next),
    Module32First=_FakeFn(mod_first),
    Module32Next=_FakeFn(mod_next),
  )


def _install_fake_win32(monkeypatch, k32):
  monkeypatch.setitem(sys.modules, "pymem", None)
  fake_wintypes = types.SimpleNamespace(
    DWORD=ctypes.c_uint32,
    BOOL=ctypes.c_int,
    HANDLE=ctypes.c_void_p,
    HMODULE=ctypes.c_void_p,
  )
  monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(kernel32=k32), raising=False)
  monkeypatch.setitem(sys.modules, "ctypes.wintypes", fake_wintypes)
  monkeypatch.setattr(ctypes, "wintypes", fake_wintypes, raising=False)


def test_windows_ctypes_backend_full_flow(monkeypatch):
  buf = bytearray(b"\x00" * 16 + b"\xca\xfe\xba\xbe" + b"\x00" * 44)
  k32 = _make_fake_kernel32(
    buf,
    [(b"other.exe", 10), (b"Sailwind.exe", 42)],
    [(b"kernel32.dll", 0x1000), (b"UnityPlayer.dll", 0x5000)],
    open_fail_first=True,
  )
  _install_fake_win32(monkeypatch, k32)
  wma = memhack.WindowsMemoryAccess("Sailwind.exe")
  assert wma.pid == 42
  assert wma.process_handle == 142
  assert wma.read_bytes(16, 4) == b"\xca\xfe\xba\xbe"
  assert wma.write_bytes(0, b"\x01\x02") == 2
  assert wma.read_bytes(0, 2) == b"\x01\x02"
  assert wma.pattern_scan_all(rb"\xca\xfe\xba\xbe") == 16
  assert wma.module_base("UnityPlayer.dll") == 0x5000
  with pytest.raises(LookupError):
    wma.module_base("missing.dll")
  with pytest.raises(OSError):
    wma.read_bytes(999, 4)
  with pytest.raises(OSError):
    wma.write_bytes(999, b"\x00")


def test_windows_ctypes_not_found(monkeypatch):
  k32 = _make_fake_kernel32(bytearray(16), [(b"other.exe", 10)], [])
  _install_fake_win32(monkeypatch, k32)
  with pytest.raises(ProcessLookupError):
    memhack.WindowsMemoryAccess("Sailwind.exe")


def test_windows_pymem_backend(monkeypatch):
  class ProcessNotFound(Exception):
    pass

  class FakePymem:
    def __init__(self, name):
      if name == "missing":
        raise ProcessNotFound()
      self.process_handle = 77

    def read_bytes(self, addr, sz):
      return b"A" * sz

    def write_bytes(self, addr, data, length):
      return length

    def pattern_scan_all(self, pat, return_multiple=False):
      return [0x10] if return_multiple else 0x10

  fake_pymem = types.ModuleType("pymem")
  fake_pymem.Pymem = FakePymem
  fake_pymem.exception = types.SimpleNamespace(ProcessNotFound=ProcessNotFound)
  fake_process = types.ModuleType("pymem.process")
  fake_process.module_from_name = lambda _h, _m: types.SimpleNamespace(lpBaseOfDll=0x9000)
  fake_pymem.process = fake_process
  monkeypatch.setitem(sys.modules, "pymem", fake_pymem)
  monkeypatch.setitem(sys.modules, "pymem.process", fake_process)
  monkeypatch.setattr(sys, "platform", "win32")

  wma = memhack.create_memory_access("Sailwind.exe")
  assert wma.process_handle == 77
  assert wma.read_bytes(0, 3) == b"AAA"
  assert wma.write_bytes(0, b"BB") == 2
  assert wma.pattern_scan_all(rb"AA") == 0x10
  assert wma.module_base("mod") == 0x9000
  with pytest.raises(ProcessLookupError):
    memhack.WindowsMemoryAccess("missing")
