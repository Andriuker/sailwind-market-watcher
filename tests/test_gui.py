import os
import tkinter as tk
from types import SimpleNamespace

import pytest

import memhack
from sailwind_watcher.config import CURRENCY_CROWNS, CURRENCY_LIONS, load_config
from sailwind_watcher.currency import CurrencyState
from sailwind_watcher.gui import (
  MarketWatcherApp,
  compute_trade_sort_arrow,
  format_amount,
  format_best_deals_text,
  format_live_lines,
)
from sailwind_watcher.i18n import Translator
from sailwind_watcher.models import Market, Product
from sailwind_watcher.scanner import LivePlayerAddresses, LivePlayerSnapshot


def test_format_helpers():
  assert format_amount(100, "L", True) == "100 L"
  assert format_amount(100, "L", False) == 100

  tr = Translator("en")
  state = CurrencyState(
    raw_rates=(0.20, 2.00, 0.40, 0.005),
    exchange_fee=0.01,
    balances={0: 9702, 1: 19, 2: 30934, 3: 0},
  )
  lines = format_live_lines(
    tr, state, {"Al'Ankh": 6, "Emerald Arch": 0, "Aestrin": 2}, {0: 38133, 1: 0, 2: 1278}
  )
  assert "9702 L" in lines[0]
  assert "40.00 L" in lines[1]
  assert "1 Lion = 2.00 Crowns" in lines[2]
  assert "Al'Ankh Lv.6 (38133)" in lines[3]

  assert "disabled" in format_best_deals_text(tr, [], {"show_best_deals": False})
  assert "no matching" in format_best_deals_text(tr, [], {"show_best_deals": True})
  sample = [{
    "Product": "Salmon", "Start Market": "Gold Rock City", "End Market": "Al'Nilem",
    "$Profit": 500, "Profit %": 50.0, "$/Pound": 2.5,
  }]
  assert "Salmon" in format_best_deals_text(tr, sample, {"show_best_deals": True})

  sort_state = {
    "primary_col": "$Profit", "primary_reverse": True,
    "secondary_col": "From", "secondary_reverse": False,
  }
  assert compute_trade_sort_arrow("$Profit", sort_state, True) == " ▲"
  assert compute_trade_sort_arrow("From", sort_state, True) == ""
  assert compute_trade_sort_arrow("From", sort_state, False) == " ⮝"
  assert compute_trade_sort_arrow("To", sort_state, False) == ""


class _DummyMem(memhack.MemoryAccess):
  def read_bytes(self, address, size):
    raise OSError("none")

  def write_bytes(self, address, data, length=None):
    return 0

  def pattern_scan_all(self, pattern, return_multiple=False):
    return [] if return_multiple else None


class _FloatMem:
  def __init__(self, vals):
    self.vals = vals

  def read_float(self, addr):
    return self.vals[addr]


def _make_fake_markets():
  specs = {"Salmon": [3, 23, 3.71], "Spices": [4, 40, 6.66]}
  data = [
    ("Gold Rock City", 0, CURRENCY_LIONS, {0: 25.0, 1: -10.0}),
    ("Al'Nilem", 1, CURRENCY_LIONS, {0: -10.0, 1: 25.0}),
    ("Alchemist's Island", 2, CURRENCY_LIONS, {0: 20.0, 1: -8.0}),
  ]
  markets = []
  for name, idx, curr, sup in data:
    mem = _FloatMem(sup)
    prods = [Product(k, i, mem, 1.0, name, specs[k]) for i, k in enumerate(specs)]
    markets.append(Market(name, idx, 1.0, prods, currency_index=curr))
  return markets


def test_gui_app_full_workflow(monkeypatch):
  if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    pytest.skip("No display available")
  cfg = load_config()
  fake_markets = _make_fake_markets()
  monkeypatch.setattr("sailwind_watcher.gui.EXPECTED_MARKET_COUNT", len(fake_markets))
  monkeypatch.setattr("sailwind_watcher.gui.scan_markets", lambda *_a: list(fake_markets))
  monkeypatch.setattr(
    "sailwind_watcher.gui.scan_live_player_addresses",
    lambda _pm: LivePlayerAddresses(0x100, 0x120, 0x200, 0x300),
  )
  monkeypatch.setattr(
    "sailwind_watcher.gui.read_live_player_snapshot",
    lambda _pm, _h: LivePlayerSnapshot(
      raw_rates=(0.20, 2.00, 0.40, 0.005),
      exchange_fee=0.01,
      balances={0: 9702, 1: 19, 2: 30934, 3: 0},
      reputation_points={0: 38133, 1: 0, 2: 1278, 3: 0},
      reputation_levels={"Al'Ankh": 6, "Emerald Arch": 0, "Aestrin": 2},
    ),
  )
  root = tk.Tk()
  root.withdraw()
  try:
    app = MarketWatcherApp(root, _DummyMem(), cfg)
    assert app.scan_button.cget("text") == "Scan For Markets"
    found = app.scan_game()
    assert len(found) == 3
    assert len(app.tree.get_children()) > 0
    assert "9702 L" in app.live_lines[0].cget("text")
    assert app.input_vars["alankh_rep"].get() == "6"
    # Auto-synced live principal by default (readonly)
    assert app.input_vars["principal"].get() == "9702"
    assert str(app.player_entries["principal"].cget("state")) == "readonly"

    # Simulate budget mode makes principal editable while keeping live currency rates
    app.simulate_principal_var.set(True)
    app.on_simulate_principal_toggle()
    assert str(app.player_entries["principal"].cget("state")) == "normal"
    app.input_vars["principal"].set("25000")
    app._apply_inputs_and_refresh()
    assert app.player.principal_for(CURRENCY_LIONS) == 25000.0
    assert app.player.use_live_currency is True

    # Disabling simulation returns to live balance automatically
    app.simulate_principal_var.set(False)
    app.on_simulate_principal_toggle()
    assert app.input_vars["principal"].get() == "9702"
    assert str(app.player_entries["principal"].cget("state")) == "readonly"

    # Switch language live
    assert "wind" in app.circular_wind_note_label.cget("text").lower()
    app.lang_var.set("es")
    app._on_language_change()
    assert app.scan_button.cget("text") == "Escanear mercados"
    assert "Saldos:" in app.live_lines[0].cget("text")
    assert "viento" in app.circular_wind_note_label.cget("text").lower()

    # Circular routes + cargo filter + refresh + sort + invalid city limit
    app.cargo_only_var.set(True)
    app.update_origin_options()
    assert "Alchemist's Island" not in app.origin_combo["values"]
    app.cargo_only_var.set(False)
    app.update_origin_options()
    app.origin_market_var.set("Gold Rock City")
    app.unlimited_cities_var.set(False)
    app.city_limit_var.set("bad")
    app.update_circular_chart()
    assert app.circular_status_label.cget("text") == app.translator.t("circular_invalid_cities")
    app.city_limit_var.set("3")
    app.update_circular_chart()
    assert len(app.circular_rendered) >= 1
    summary_vals = app.circular_tree.item(app.circular_rendered[0]["route_id"], "values")
    leg_vals = app.circular_tree.item(app.circular_rendered[0]["leg_ids"][0], "values")
    assert str(summary_vals[7]).endswith(" L")
    assert str(summary_vals[8]).endswith(" L")
    assert str(leg_vals[5]).endswith(" L")
    assert str(leg_vals[6]).endswith(" L")
    assert str(leg_vals[7]).endswith(" L")
    app.refresh_circular_values()
    app.circular_treeview_sort_column("$Profit")
    app.circular_treeview_sort_column("$Profit")
    app.circular_treeview_sort_column("From")

    # Trade table sorting and manual input validation
    app.treeview_sort_column("$Profit")
    app.treeview_sort_column("From")
    app.single_sort_var.set(False)
    app.treeview_sort_column("Profit %")
    app.treeview_sort_column("Profit %")
    app.treeview_sort_column("Qnty")
    app.use_live_currency_var.set(False)
    app.on_live_currency_toggle()
    summary_manual = app.circular_tree.item(app.circular_rendered[0]["route_id"], "values")
    assert not str(summary_manual[7]).endswith(" L")
    app.input_vars["principal"].set("5000")
    app._apply_inputs_and_refresh()
    app.input_vars["alankh_rep"].set("99")
    app.update_values()
    app._on_mouse_wheel(SimpleNamespace(delta=120), app.tree)
    app._on_mouse_wheel(SimpleNamespace(delta=-120), app.tree)
  finally:
    root.destroy()


def test_gui_sanity_check_failures(monkeypatch):
  if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    pytest.skip("No display available")
  cfg = load_config()
  fake_markets = _make_fake_markets()
  root = tk.Tk()
  root.withdraw()
  try:
    app = MarketWatcherApp(root, _DummyMem(), cfg)
    # Market count sanity failure
    monkeypatch.setattr("sailwind_watcher.gui.scan_markets", lambda *_a: fake_markets[:1])
    assert app.scan_game() == []
    assert "1.0.2" in app.status_label.cget("text")

    # Live snapshot sanity failure falls back to manual mode
    monkeypatch.setattr("sailwind_watcher.gui.EXPECTED_MARKET_COUNT", len(fake_markets))
    monkeypatch.setattr("sailwind_watcher.gui.scan_markets", lambda *_a: list(fake_markets))
    monkeypatch.setattr(
      "sailwind_watcher.gui.scan_live_player_addresses",
      lambda _pm: LivePlayerAddresses(0x100, 0x120, 0x200, 0x300),
    )
    monkeypatch.setattr(
      "sailwind_watcher.gui.read_live_player_snapshot",
      lambda _pm, _h: LivePlayerSnapshot(
        raw_rates=(-1.0, 2.0, 0.4, 0.005),
        exchange_fee=0.01,
        balances={0: 100, 1: 0, 2: 0, 3: 0},
        reputation_points={0: 0, 1: 0, 2: 0, 3: 0},
        reputation_levels={"Al'Ankh": 0, "Emerald Arch": 0, "Aestrin": 0},
      ),
    )
    found = app.scan_game()
    assert len(found) == 3
    assert app.live_handles is None
    assert app.player.use_live_currency is False
    assert "sanity check" in app.live_lines[0].cget("text").lower()
  finally:
    root.destroy()
