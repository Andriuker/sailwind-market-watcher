import os
import sys
import types

import pytest

import main


def test_suppress_wine_debug_noop_on_posix(monkeypatch):
  monkeypatch.setattr(os, "name", "posix")
  main._suppress_wine_debug_on_nt()


def test_suppress_wine_debug_on_nt_with_wine(monkeypatch):
  monkeypatch.setattr(os, "name", "nt")
  monkeypatch.delenv("WINEDEBUG", raising=False)
  fake_ctypes = types.SimpleNamespace(
    windll=types.SimpleNamespace(
      ntdll=types.SimpleNamespace(wine_get_version=lambda: "9.0")
    )
  )
  monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
  monkeypatch.setattr(os, "open", lambda *_a, **_kw: 99)
  monkeypatch.setattr(os, "dup2", lambda *_a, **_kw: None)
  monkeypatch.setattr(os, "close", lambda *_a, **_kw: None)
  monkeypatch.setattr(main.subprocess, "call", lambda *_a, **_kw: 7)
  exited = []
  monkeypatch.setattr(os, "_exit", lambda code: exited.append(code))
  main._suppress_wine_debug_on_nt()
  assert os.environ.get("WINEDEBUG") == "-all"
  assert exited == [7]


def test_run_exits_on_attach_error(monkeypatch):
  monkeypatch.setattr(main, "_suppress_wine_debug_on_nt", lambda: None)

  def fail_attach(_name):
    raise ProcessLookupError("not running")

  monkeypatch.setattr(main, "create_memory_access", fail_attach)
  with pytest.raises(SystemExit) as exc:
    main.run("Sailwind.exe")
  assert exc.value.code == 1


def test_run_launches_app(monkeypatch):
  monkeypatch.setattr(main, "_suppress_wine_debug_on_nt", lambda: None)
  monkeypatch.setattr(main, "create_memory_access", lambda _name: "fake_pm")
  monkeypatch.setattr(main, "load_config", lambda: {"ok": True})
  events = []

  class FakeRoot:
    def after(self, ms, fn):
      events.append(("after", ms))

    def mainloop(self):
      events.append(("mainloop",))

  class FakeApp:
    def __init__(self, root, pm, cfg):
      events.append(("app", pm, cfg))

    def update_loop(self):
      pass

  monkeypatch.setattr(main.tk, "Tk", FakeRoot)
  monkeypatch.setattr(main, "MarketWatcherApp", FakeApp)
  main.run("Sailwind.exe")
  assert events[0] == ("app", "fake_pm", {"ok": True})
  assert events[1] == ("after", main.REFRESH_INTERVAL_MS)
  assert events[2] == ("mainloop",)
