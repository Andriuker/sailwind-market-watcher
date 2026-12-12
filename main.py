"""Entry point for Sailwind Market Watcher."""

import os
import subprocess
import sys
import tkinter as tk

from memhack import create_memory_access
from sailwind_watcher.config import load_config
from sailwind_watcher.gui import MarketWatcherApp

PROCESS_NAME = "Sailwind.exe"
REFRESH_INTERVAL_MS = 30000


def _suppress_wine_debug_on_nt():
  if os.name != "nt" or os.environ.get("WINEDEBUG"):
    return
  try:
    import ctypes
    if hasattr(ctypes.windll.ntdll, "wine_get_version"):
      os.environ["WINEDEBUG"] = "-all"
      null_fd = os.open(os.devnull, os.O_WRONLY)
      os.dup2(null_fd, 2)
      os.close(null_fd)
      ret = subprocess.call([sys.executable, *sys.argv])
      os._exit(ret)
  except Exception:
    pass


def run(process_name=PROCESS_NAME):
  """Attach to Sailwind and launch the Tkinter desktop interface."""
  _suppress_wine_debug_on_nt()
  print("=== Island Market Scanner ===")
  try:
    pm = create_memory_access(process_name)
  except (ProcessLookupError, PermissionError, OSError, RuntimeError) as exc:
    print(f"Error: unable to attach to {process_name}: {exc}")
    raise SystemExit(1) from exc

  config = load_config()
  root = tk.Tk()
  app = MarketWatcherApp(root, pm, config)
  root.after(REFRESH_INTERVAL_MS, app.update_loop)
  root.mainloop()


if __name__ == "__main__":
  run()
