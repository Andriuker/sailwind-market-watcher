import logging
import os
import struct
import sys
from abc import ABC, abstractmethod
from pathlib import Path

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 1024 * 1024
_SKIPPED_LINUX_PATHS = {"[vvar]", "[vvar_vclock]"}
_WIN_MEM_COMMIT = 0x1000
_WIN_PAGE_GUARD = 0x100
_WIN_PAGE_NOACCESS = 0x01
_WIN_READABLE_PROTECTIONS = {0x02, 0x04, 0x08, 0x20, 0x40, 0x80}


def encode_bytes_pattern(raw_bytes):
  r"""Encode raw bytes into \xHH pattern syntax."""
  return rb"".join(f"\\x{byte:02x}".encode() for byte in raw_bytes)


def _parse_pattern(pattern):
  if isinstance(pattern, str):
    pattern = pattern.encode("latin1")
  values = _decode_pattern_tokens(pattern)
  if not values:
    raise ValueError("Memory pattern cannot be empty")
  raw = bytes(value if value is not None else 0 for value in values)
  mask = bytes(0 if value is None else 0xFF for value in values)
  return raw, mask


def _decode_pattern_tokens(pattern):
  values = []
  index = 0
  while index < len(pattern):
    byte_val, step = _read_pattern_token(pattern, index)
    values.append(byte_val)
    index += step
  return values


def _read_pattern_token(pattern, index):
  value = pattern[index]
  if value == ord("."):
    return None, 1
  if value == ord("\\") and index + 3 < len(pattern) and pattern[index + 1] == ord("x"):
    try:
      return int(pattern[index + 2:index + 4], 16), 4
    except ValueError as exc:
      raise ValueError("Invalid memory pattern") from exc
  return value, 1


def _prepare_pattern_anchor(raw_pattern, mask):
  best_start = 0
  best_length = 0
  run_start = None
  for index, mask_byte in enumerate(mask + b"\0"):
    if mask_byte and run_start is None:
      run_start = index
    elif not mask_byte and run_start is not None:
      if index - run_start > best_length:
        best_start = run_start
        best_length = index - run_start
      run_start = None
  return raw_pattern[best_start:best_start + best_length], best_start, best_length


def _matches_at(chunk, start, raw_pattern, mask):
  end = start + len(raw_pattern)
  if start < 0 or end > len(chunk):
    return False
  candidate = chunk[start:end]
  return all(
    not mask_byte or cand_byte == pat_byte
    for cand_byte, pat_byte, mask_byte in zip(candidate, raw_pattern, mask)
  )


def _candidate_starts(chunk, pattern_size, needle, best_start, best_length):
  if not best_length:
    return range(max(0, len(chunk) - pattern_size + 1))
  starts = []
  search_from = 0
  while True:
    anchor = chunk.find(needle, search_from)
    if anchor < 0:
      return starts
    starts.append(anchor - best_start)
    search_from = anchor + 1


def _scan_chunk_for_pattern(
    chunk, base_offset, raw_pattern, mask, anchor_info, seen, results, return_multiple
):
  needle, best_start, best_length = anchor_info
  for start in _candidate_starts(chunk, len(raw_pattern), needle, best_start, best_length):
    if not _matches_at(chunk, start, raw_pattern, mask):
      continue
    address = base_offset + start
    if address in seen:
      continue
    seen.add(address)
    results.append(address)
    if not return_multiple:
      return True
  return False


def _scan_regions(read_bytes_fn, regions, pattern, return_multiple=False, on_error=None):
  raw_pattern, mask = _parse_pattern(pattern)
  anchor_info = _prepare_pattern_anchor(raw_pattern, mask)
  overlap = len(raw_pattern) - 1
  results = []
  seen = set()
  for start, end in regions:
    if _scan_single_region(
        read_bytes_fn, start, end, raw_pattern, mask,
        anchor_info, overlap, seen, results, return_multiple, on_error
    ):
      return results[0]
  if return_multiple:
    return results
  return results[0] if results else None


def _scan_single_region(
    read_bytes_fn, start, end, raw_pattern, mask,
    anchor_info, overlap, seen, results, return_multiple, on_error
):
  offset = start
  while offset < end:
    read_size = min(_CHUNK_SIZE, end - offset)
    try:
      chunk = read_bytes_fn(offset, read_size)
    except OSError as exc:
      if on_error is not None:
        on_error(offset, offset + read_size, exc)
      return False
    if _scan_chunk_for_pattern(
        chunk, offset, raw_pattern, mask, anchor_info, seen, results, return_multiple
    ):
      return True
    if read_size == end - offset:
      return False
    offset += read_size - overlap
  return False


class MemoryAccess(ABC):
  """Platform-neutral process-memory access interface."""

  @abstractmethod
  def read_bytes(self, address, size):
    raise NotImplementedError

  @abstractmethod
  def write_bytes(self, address, data, length=None):
    raise NotImplementedError

  @abstractmethod
  def pattern_scan_all(self, pattern, return_multiple=False):
    raise NotImplementedError

  def read_int(self, address):
    return struct.unpack("<i", self.read_bytes(address, 4))[0]

  def read_float(self, address):
    return struct.unpack("<f", self.read_bytes(address, 4))[0]

  def read_long(self, address):
    return self.read_int(address)

  def read_longlong(self, address):
    return struct.unpack("<q", self.read_bytes(address, 8))[0]

  def write_int(self, address, value):
    self.write_bytes(address, struct.pack("<i", value))

  def write_float(self, address, value):
    self.write_bytes(address, struct.pack("<f", value))

  def write_long(self, address, value):
    self.write_int(address, value)

  def write_longlong(self, address, value):
    self.write_bytes(address, struct.pack("<q", value))


def _configure_win32_prototypes(kernel32, ctypes_mod, wintypes_mod):
  kernel32.OpenProcess.argtypes = [wintypes_mod.DWORD, wintypes_mod.BOOL, wintypes_mod.DWORD]
  kernel32.OpenProcess.restype = wintypes_mod.HANDLE
  kernel32.CloseHandle.argtypes = [wintypes_mod.HANDLE]
  kernel32.CloseHandle.restype = wintypes_mod.BOOL
  rw_args = [
    wintypes_mod.HANDLE, ctypes_mod.c_void_p, ctypes_mod.c_void_p,
    ctypes_mod.c_size_t, ctypes_mod.POINTER(ctypes_mod.c_size_t),
  ]
  kernel32.ReadProcessMemory.argtypes = rw_args
  kernel32.ReadProcessMemory.restype = wintypes_mod.BOOL
  kernel32.WriteProcessMemory.argtypes = rw_args
  kernel32.WriteProcessMemory.restype = wintypes_mod.BOOL
  kernel32.VirtualQueryEx.argtypes = [
    wintypes_mod.HANDLE, ctypes_mod.c_void_p, ctypes_mod.c_void_p, ctypes_mod.c_size_t,
  ]
  kernel32.VirtualQueryEx.restype = ctypes_mod.c_size_t
  kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes_mod.DWORD, wintypes_mod.DWORD]
  kernel32.CreateToolhelp32Snapshot.restype = wintypes_mod.HANDLE


def _is_win_region_readable(state, protect):
  if state != _WIN_MEM_COMMIT:
    return False
  if protect & (_WIN_PAGE_GUARD | _WIN_PAGE_NOACCESS):
    return False
  return (protect & 0xFF) in _WIN_READABLE_PROTECTIONS


class WindowsMemoryAccess(MemoryAccess):
  """Adapter preserving Pymem implementation with pure-ctypes fallback."""

  def __init__(self, process_name):
    try:
      import pymem
      self._backend = "pymem"
      try:
        self._pm = pymem.Pymem(process_name)
      except pymem.exception.ProcessNotFound as exc:
        raise ProcessLookupError(f"{process_name} is not running") from exc
    except ModuleNotFoundError:
      self._backend = "ctypes"
      self._init_ctypes(process_name)

  def _init_ctypes(self, process_name):
    import ctypes
    from ctypes import wintypes

    self._kernel32 = ctypes.windll.kernel32
    _configure_win32_prototypes(self._kernel32, ctypes, wintypes)
    pid = self._find_process_id_ctypes(process_name)
    if pid is None:
      raise ProcessLookupError(f"{process_name} is not running")
    self.pid = pid
    self._handle = self._open_win32_handle(pid, process_name)

  def _open_win32_handle(self, pid, process_name):
    handle = self._kernel32.OpenProcess(0x1F0FFF, False, pid)
    if not handle:
      handle = self._kernel32.OpenProcess(0x0010 | 0x0400, False, pid)
    if not handle:
      raise PermissionError(f"Cannot open process {process_name} (PID {pid})")
    return handle

  def _find_process_id_ctypes(self, process_name):
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32(ctypes.Structure):
      _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260),
      ]

    h_snap = self._kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if h_snap in (-1, 0, None):
      return None
    entry = PROCESSENTRY32(dwSize=ctypes.sizeof(PROCESSENTRY32))
    wanted = process_name.lower().encode("latin1")
    try:
      if not self._kernel32.Process32First(h_snap, ctypes.byref(entry)):
        return None
      while entry.szExeFile.lower() != wanted:
        if not self._kernel32.Process32Next(h_snap, ctypes.byref(entry)):
          return None
      return entry.th32ProcessID
    finally:
      self._kernel32.CloseHandle(h_snap)

  @property
  def process_handle(self):
    return self._pm.process_handle if self._backend == "pymem" else self._handle

  def read_bytes(self, address, size):
    if self._backend == "pymem":
      return self._pm.read_bytes(address, size)
    import ctypes
    buf = ctypes.create_string_buffer(size)
    bytes_read = ctypes.c_size_t(0)
    ok = self._kernel32.ReadProcessMemory(
      self._handle, ctypes.c_void_p(address), buf, size, ctypes.byref(bytes_read)
    )
    if not ok:
      raise OSError(f"ReadProcessMemory failed at {address:#x}")
    return buf.raw[:bytes_read.value]

  def write_bytes(self, address, data, length=None):
    to_write = len(data) if length is None else length
    if self._backend == "pymem":
      return self._pm.write_bytes(address, data, to_write)
    import ctypes
    written = ctypes.c_size_t(0)
    ok = self._kernel32.WriteProcessMemory(
      self._handle, ctypes.c_void_p(address), data, to_write, ctypes.byref(written)
    )
    if not ok:
      raise OSError(f"WriteProcessMemory failed at {address:#x}")
    return written.value

  def pattern_scan_all(self, pattern, return_multiple=False):
    if self._backend == "pymem":
      return self._pm.pattern_scan_all(pattern, return_multiple=return_multiple)
    return _scan_regions(
      self.read_bytes, self._readable_regions_ctypes(), pattern, return_multiple
    )

  def _readable_regions_ctypes(self):
    import ctypes
    from ctypes import wintypes

    class MEMORY_BASIC_INFORMATION(ctypes.Structure):
      _fields_ = [
        ("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD), ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD), ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
      ]

    mbi = MEMORY_BASIC_INFORMATION()
    address = 0
    while address < 0x7FFFFFFFFFFF:
      queried = self._kernel32.VirtualQueryEx(
        self._handle, ctypes.c_void_p(address), ctypes.byref(mbi), ctypes.sizeof(mbi)
      )
      if not queried:
        break
      base = mbi.BaseAddress or address
      size = mbi.RegionSize or 4096
      if _is_win_region_readable(mbi.State, mbi.Protect):
        yield base, base + size
      address = base + size

  def module_base(self, module_name):
    if self._backend == "pymem":
      import pymem.process
      return pymem.process.module_from_name(
        self._pm.process_handle, module_name
      ).lpBaseOfDll
    return self._module_base_ctypes(module_name)

  def _module_base_ctypes(self, module_name):
    import ctypes
    from ctypes import wintypes

    class MODULEENTRY32(ctypes.Structure):
      _fields_ = [
        ("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wintypes.DWORD), ("hModule", wintypes.HMODULE),
        ("szModule", ctypes.c_char * 256), ("szExePath", ctypes.c_char * 260),
      ]

    h_snap = self._kernel32.CreateToolhelp32Snapshot(0x00000008 | 0x00000010, self.pid)
    if h_snap in (-1, 0, None):
      raise LookupError(f"Could not create module snapshot for {module_name}")
    entry = MODULEENTRY32(dwSize=ctypes.sizeof(MODULEENTRY32))
    wanted = module_name.lower().encode("latin1")
    try:
      if not self._kernel32.Module32First(h_snap, ctypes.byref(entry)):
        raise LookupError(f"Module {module_name!r} was not found in process modules")
      while entry.szModule.lower() != wanted:
        if not self._kernel32.Module32Next(h_snap, ctypes.byref(entry)):
          raise LookupError(f"Module {module_name!r} was not found in process modules")
      return entry.modBaseAddr
    finally:
      self._kernel32.CloseHandle(h_snap)


def _parse_maps_entry(line):
  fields = line.split(None, 5)
  if len(fields) < 2:
    return None
  pathname = fields[5] if len(fields) == 6 else ""
  return fields[0], fields[1], pathname


def _is_skipped_linux_path(pathname):
  return (
    pathname in _SKIPPED_LINUX_PATHS
    or pathname.startswith("/dev/")
    or pathname.startswith("anon_inode:")
  )


class LinuxMemoryAccess(MemoryAccess):
  """Reads a game process running under Wine via Linux procfs."""

  def __init__(self, process_name, proc_root=Path("/proc")):
    self.pid = find_wine_pid(process_name, proc_root=proc_root)
    self.process_path = proc_root / str(self.pid)
    self._mem_fd = None
    self._validate_target(process_name)

  def _read_maps_lines(self):
    try:
      return (self.process_path / "maps").read_text(
        encoding="utf-8", errors="ignore"
      ).splitlines()
    except OSError as exc:
      raise OSError(f"Cannot read {self.process_path / 'maps'}") from exc

  def _validate_target(self, process_name):
    wanted = Path(process_name).name.lower()
    try:
      lines = self._read_maps_lines()
    except OSError as exc:
      raise ProcessLookupError(f"Cannot inspect mappings for PID {self.pid}") from exc
    mapped_names = {
      Path(parsed[2]).name.lower()
      for line in lines
      if (parsed := _parse_maps_entry(line)) and parsed[2]
    }
    if wanted not in mapped_names:
      raise ProcessLookupError(
        f"PID {self.pid} does not map {process_name!r}; "
        "the selected process is likely a Wine launcher"
      )

  def _memory_fd(self):
    if self._mem_fd is None:
      try:
        self._mem_fd = os.open(self.process_path / "mem", os.O_RDONLY | os.O_CLOEXEC)
      except OSError as exc:
        raise PermissionError(
          f"Cannot open {self.process_path / 'mem'}; check ptrace permissions"
        ) from exc
    return self._mem_fd

  def read_bytes(self, address, size):
    if address < 0 or size < 0:
      raise ValueError("Memory address and size must be non-negative")
    data = os.pread(self._memory_fd(), size, address)
    if len(data) != size:
      raise OSError(f"Short read at {address:#x}: expected {size}, got {len(data)}")
    return data

  def write_bytes(self, address, data, length=None):
    raise PermissionError("Linux memory writes are not supported")

  def _readable_regions(self):
    for line in self._read_maps_lines():
      parsed = _parse_maps_entry(line)
      if not parsed or not parsed[1].startswith("r") or _is_skipped_linux_path(parsed[2]):
        continue
      start_text, end_text = parsed[0].split("-", 1)
      yield int(start_text, 16), int(end_text, 16)

  def pattern_scan_all(self, pattern, return_multiple=False):
    def log_skip(start, end, exc):
      logger.debug(
        "Skipping unreadable mapping chunk pid=%s range=%#x-%#x: %s",
        self.pid, start, end, exc,
      )
    return _scan_regions(
      self.read_bytes, self._readable_regions(), pattern, return_multiple, log_skip
    )

  def module_base(self, module_name):
    wanted = module_name.lower()
    for line in self._read_maps_lines():
      parsed = _parse_maps_entry(line)
      if parsed and parsed[2].lower().endswith(wanted):
        return int(parsed[0].split("-", 1)[0], 16)
    raise LookupError(f"Module {module_name!r} was not found in process maps")


def _inspect_proc_entry(entry):
  try:
    tokens = [
      token.decode(errors="ignore")
      for token in (entry / "cmdline").read_bytes().split(b"\0")
      if token
    ]
    comm = (entry / "comm").read_text(errors="ignore").strip().lower()
    maps = (entry / "maps").read_text(encoding="utf-8", errors="ignore").splitlines()
  except (OSError, UnicodeError):
    return None
  basenames = {Path(token.replace("\\", "/")).name.lower() for token in tokens}
  mapped_names = {
    Path(parsed[2]).name.lower()
    for line in maps
    if (parsed := _parse_maps_entry(line)) and parsed[2]
  }
  return basenames, comm, mapped_names


def find_wine_pid(process_name, proc_root=Path("/proc")):
  wanted = Path(process_name).name.lower()
  mapped_candidates = []
  exact_candidates = []
  for entry in proc_root.iterdir():
    if not entry.name.isdigit():
      continue
    info = _inspect_proc_entry(entry)
    if info is None:
      continue
    basenames, comm, mapped_names = info
    pid = int(entry.name)
    if wanted in mapped_names:
      mapped_candidates.append(pid)
    elif wanted in basenames or comm == wanted:
      exact_candidates.append(pid)
  candidates = sorted(mapped_candidates or exact_candidates)
  if not candidates:
    raise ProcessLookupError(f"Could not find Wine process for {process_name!r}")
  return candidates[0]


def create_memory_access(process_name):
  if sys.platform == "win32":
    return WindowsMemoryAccess(process_name)
  if sys.platform.startswith("linux"):
    return LinuxMemoryAccess(process_name)
  raise RuntimeError(f"Unsupported platform: {sys.platform}")


def get_address(memory, chain):
  module_name, base_offset, offsets = chain
  try:
    address = memory.module_base(module_name) + base_offset
    for offset in offsets:
      address = memory.read_longlong(address) + offset
    return address
  except Exception as exc:
    print(f"Error reading memory: {exc}")
    return None


_READERS = {
  "int": lambda mem, addr: mem.read_int(addr),
  "float": lambda mem, addr: mem.read_float(addr),
  "long": lambda mem, addr: mem.read_long(addr),
  "long long": lambda mem, addr: mem.read_longlong(addr),
  "BE_float": lambda mem, addr: struct.unpack(">f", mem.read_bytes(addr, 4))[0],
  "BE_int": lambda mem, addr: struct.unpack(">i", mem.read_bytes(addr, 4))[0],
}

_WRITERS = {
  "int": lambda mem, addr, val: mem.write_int(addr, val),
  "float": lambda mem, addr, val: mem.write_float(addr, val),
  "long": lambda mem, addr, val: mem.write_long(addr, val),
  "long long": lambda mem, addr, val: mem.write_longlong(addr, val),
  "BE_float": lambda mem, addr, val: mem.write_bytes(addr, struct.pack(">f", val)),
  "BE_int": lambda mem, addr, val: mem.write_bytes(addr, struct.pack(">i", val)),
}


def read_game_memory(memory, address, data_type):
  try:
    reader = _READERS.get(data_type)
    if reader is None:
      raise ValueError(f"Unsupported data type specified for reading: {data_type}")
    return reader(memory, address)
  except Exception as exc:
    print(f"Error reading memory: {exc}")
    return None


def write_game_memory(memory, address, data_type, value):
  try:
    writer = _WRITERS.get(data_type)
    if writer is None:
      raise ValueError(f"Unsupported data type specified for writing: {data_type}")
    writer(memory, address, value)
  except Exception as exc:
    print(f"Error writing memory: {exc}")


def find_memory_address(memory, address):
  address_bytes = address.to_bytes(8, byteorder="little")
  return memory.pattern_scan_all(encode_bytes_pattern(address_bytes), return_multiple=True)
