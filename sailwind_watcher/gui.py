"""Tkinter desktop UI for Sailwind Market Watcher."""

import os
import tkinter as tk
from tkinter import ttk

try:
  from PIL import Image, ImageTk
  HAS_PIL = True
except ImportError:
  HAS_PIL = False

from sailwind_watcher import __version__
from sailwind_watcher.circular import (
  circular_sort_value,
  generate_circular_routes,
  refresh_circular_route,
  sort_circular_routes,
)
from sailwind_watcher.config import (
  CURRENCY_CROWNS,
  CURRENCY_DRAGONS,
  CURRENCY_GOLD,
  CURRENCY_LIONS,
  IslandGroups,
  Products,
)
from sailwind_watcher.i18n import SUPPORTED_LANGUAGES, Translator
from sailwind_watcher.models import Player
from sailwind_watcher.scanner import (
  EXPECTED_MARKET_COUNT,
  TESTED_SAILWIND_VERSION,
  read_live_player_snapshot,
  scan_live_player_addresses,
  scan_markets,
  validate_live_snapshot,
  validate_markets,
)
from sailwind_watcher.trading import (
  generate_trade_routes,
  get_profit_tag,
  sort_trade_routes,
  summarize_best_deals,
)

ISLAND_NAMES = (
  "Al'Ankh", "Aestrin", "Chronos", "Happy Bay", "Emerald Arch", "Fire Fish Lagoon",
)
TRADE_COLUMNS = (
  "From", "To", "Product", "Qnty", "$Buy", "$Sell", "$Profit",
  "Profit %", "$/Pound", "$/Item",
)
TRADE_COL_KEYS = {
  "From": "col_from", "To": "col_to", "Product": "col_product", "Qnty": "col_qnty",
  "$Buy": "col_buy", "$Sell": "col_sell", "$Profit": "col_profit",
  "Profit %": "col_profit_pct", "$/Pound": "col_per_pound", "$/Item": "col_per_item",
}
TRADE_COL_WIDTHS = {
  "From": 95, "To": 95, "Product": 85, "Qnty": 45, "$Buy": 65,
  "$Sell": 65, "$Profit": 65, "Profit %": 55, "$/Pound": 55, "$/Item": 55,
}
CIRCULAR_COLUMNS = (
  "From", "To", "Cities", "Product", "Qnty", "$Buy", "$Sell",
  "$Profit", "$Return", "Distance", "Profit/Distance",
)
CIRCULAR_COL_KEYS = {
  "From": "col_from", "To": "col_to", "Cities": "col_cities", "Product": "col_product",
  "Qnty": "col_qnty", "$Buy": "col_buy", "$Sell": "col_sell",
  "$Profit": "col_total_profit", "$Return": "col_return_profit",
  "Distance": "col_distance", "Profit/Distance": "col_profit_distance",
}
CIRCULAR_SORTABLE = {"Cities", "$Profit", "$Return", "Distance", "Profit/Distance"}
PRIMARY_SORTABLE = {"From", "To"}
SECONDARY_SORTABLE = {"$Profit", "Profit %", "$/Pound", "$/Item"}
TREE_TAGS = {
  "default": "#222222", "high-profit": "#051139", "profit": "#003300",
  "loss": "#4D0000", "neutral": "#CC7F00",
}


def format_amount(amount, currency_code, show_code):
  """Format a monetary amount with optional regional currency code."""
  return f"{amount} {currency_code}" if show_code else amount


def format_live_lines(translator, currency_state, rep_levels, rep_points):
  """Build the localized 4-line summary of live balances, rates, cross-rates, and guilds."""
  balances = currency_state.balances
  line_balances = translator.t(
    "live_balances_fmt",
    lions=balances.get(CURRENCY_LIONS, 0),
    dragons=balances.get(CURRENCY_DRAGONS, 0),
    crowns=balances.get(CURRENCY_CROWNS, 0),
    gold=balances.get(CURRENCY_GOLD, 0),
  )
  line_rates = translator.t(
    "live_rates_fmt",
    lions=currency_state.rate_vs_gold(CURRENCY_LIONS),
    dragons=currency_state.rate_vs_gold(CURRENCY_DRAGONS),
    crowns=currency_state.rate_vs_gold(CURRENCY_CROWNS),
    fee=currency_state.exchange_fee * 100.0,
  )
  line_cross = translator.t(
    "live_cross_fmt",
    l_to_c=currency_state.exchange_rate(CURRENCY_LIONS, CURRENCY_CROWNS),
    l_to_d=currency_state.exchange_rate(CURRENCY_LIONS, CURRENCY_DRAGONS),
    c_to_d=currency_state.exchange_rate(CURRENCY_CROWNS, CURRENCY_DRAGONS),
  )
  line_rep = translator.t(
    "live_rep_fmt",
    alankh=rep_levels.get("Al'Ankh", 0),
    alankh_pts=rep_points.get(CURRENCY_LIONS, 0),
    emerald=rep_levels.get("Emerald Arch", 0),
    emerald_pts=rep_points.get(CURRENCY_DRAGONS, 0),
    aestrin=rep_levels.get("Aestrin", 0),
    aestrin_pts=rep_points.get(CURRENCY_CROWNS, 0),
  )
  return (line_balances, line_rates, line_cross, line_rep)


def format_best_deals_text(translator, routes, profit_settings):
  """Format the localized Best Deals banner text."""
  if not profit_settings.get("show_best_deals", True):
    return translator.t("best_deals_disabled")
  summary = summarize_best_deals(routes)
  if summary is None:
    return translator.t("best_deals_none")
  bp, bpct, blb = summary["profit"], summary["percent"], summary["pound"]
  return translator.t(
    "best_deals_summary",
    p_prod=bp["Product"], p_from=bp["Start Market"], p_to=bp["End Market"], p_val=bp["$Profit"],
    pct_prod=bpct["Product"], pct_from=bpct["Start Market"], pct_to=bpct["End Market"], pct_val=bpct["Profit %"],
    lb_prod=blb["Product"], lb_from=blb["Start Market"], lb_to=blb["End Market"], lb_val=blb["$/Pound"],
  )


def compute_trade_sort_arrow(col, sort_state, single_sort):
  """Return sort direction indicator for a trade column header."""
  if col == sort_state["primary_col"]:
    return " ▲" if sort_state["primary_reverse"] else " ▼"
  if not single_sort and col == sort_state["secondary_col"]:
    return " ⮟" if sort_state["secondary_reverse"] else " ⮝"
  return ""


def create_tooltip(widget, text_getter):
  """Attach a dynamic localized tooltip to a Tkinter widget."""
  ttk.Style().configure(
    "Tooltip.TLabel", background="#e0f3ff", foreground="#2c3e50",
    relief="solid", borderwidth=0, font=("Tahoma", 8),
  )

  def show_tip(event):
    if hasattr(widget, "tooltip_window") and widget.tooltip_window.winfo_exists():
      return
    tip = tk.Toplevel(widget)
    tip.wm_overrideredirect(True)
    tip.wm_geometry(f"+{event.x_root + 25}+{event.y_root - 5}")
    ttk.Label(tip, text=text_getter(), style="Tooltip.TLabel", padding=3).pack()
    widget.tooltip_window = tip

  def hide_tip(_event):
    if hasattr(widget, "tooltip_window"):
      widget.tooltip_window.destroy()
      del widget.tooltip_window

  widget.bind("<Enter>", show_tip)
  widget.bind("<Leave>", hide_tip)


class MarketWatcherApp:
  """Main Tkinter GUI controller for Sailwind Market Watcher."""

  def __init__(self, root, pm, config):
    self.root = root
    self.pm = pm
    self.config = config
    self.products = Products(config["products"])
    self.island_groups = IslandGroups(
      config["island_groups"],
      config.get("cargo_transport_markets", []),
      config.get("coordinates", {}),
    )
    self.profit_settings = config.get("profit_percent_settings", {})
    default_lang = config.get("ui_settings", {}).get("language", "en")
    self.translator = Translator(default_lang)
    self.player = Player(config.get("player_settings", {}))
    self.markets = []
    self.live_handles = None
    self.live_sanity_error = None
    self.circular_rendered = []
    self.last_trade_routes = []
    self.sort_state = {
      "primary_col": "$Profit", "primary_reverse": True,
      "secondary_col": "$Profit", "secondary_reverse": True,
    }
    self.circular_sort_state = {"column": "Profit/Distance", "reverse": True}

    self._configure_window()
    self._build_top_bar()
    self._build_controls_area()
    self._build_tables()
    self.apply_language()

  def _configure_window(self):
    self.root.geometry("1240x880")
    self.root.minsize(980, 680)
    self._load_icon()
    style = ttk.Style(self.root)
    style.theme_use("clam")
    style.configure("Treeview.Heading", font=("TkDefaultFont", 9, "bold"), background="#e0f3ff")
    style.configure("Treeview", rowheight=22, foreground="#222222")
    style.map("Treeview", foreground=[("selected", "#222222")])
    self.root.grid_rowconfigure(2, weight=1)
    self.root.grid_columnconfigure(0, weight=1)

  def _load_icon(self):
    if not os.path.exists("boat.ico"):
      return
    try:
      if HAS_PIL:
        self._icon = ImageTk.PhotoImage(Image.open("boat.ico"))
        self.root.iconphoto(True, self._icon)
      else:
        self.root.iconbitmap("boat.ico")
    except Exception:
      pass

  def _build_top_bar(self):
    bar = ttk.Frame(self.root, padding="4")
    bar.grid(row=0, column=0, sticky="ew", padx=3, pady=2)
    bar.grid_columnconfigure(1, weight=1)
    self.scan_button = ttk.Button(bar, command=self.scan_game)
    self.scan_button.grid(row=0, column=0, sticky="w", padx=(0, 8))
    self.status_label = ttk.Label(bar, text="", font=("Arial", 10))
    self.status_label.grid(row=0, column=1, sticky="w")
    self.lang_label = ttk.Label(bar)
    self.lang_label.grid(row=0, column=2, sticky="e", padx=(8, 4))
    self.lang_var = tk.StringVar(value=self.translator.language)
    lang_combo = ttk.Combobox(
      bar, textvariable=self.lang_var, values=SUPPORTED_LANGUAGES,
      state="readonly", width=5,
    )
    lang_combo.grid(row=0, column=3, sticky="e")
    lang_combo.bind("<<ComboboxSelected>>", self._on_language_change)

  def _build_controls_area(self):
    top = ttk.Frame(self.root, padding="6")
    top.grid(row=1, column=0, sticky="nsew")
    top.grid_columnconfigure(0, weight=1)
    top.grid_columnconfigure(1, weight=2)
    self._build_player_frame(top)
    self._build_right_panels(top)

  def _build_player_frame(self, parent):
    self.player_frame = ttk.LabelFrame(parent, padding="4")
    self.player_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    self.player_frame.columnconfigure(1, weight=1)

    self.input_vars = {
      "principal": tk.StringVar(value=self.player.principal),
      "conversion_rate": tk.StringVar(value=self.player.conversion_rate),
      "mass_limit": tk.StringVar(value=self.player.mass_limit),
      "volume_limit": tk.StringVar(value=self.player.volume_limit),
      "min_profit": tk.StringVar(value=self.player.min_profit),
      "alankh_rep": tk.StringVar(value=self.player.reputation_levels.get("Al'Ankh", 0)),
      "emerald_rep": tk.StringVar(value=self.player.reputation_levels.get("Emerald Arch", 0)),
      "aestrin_rep": tk.StringVar(value=self.player.reputation_levels.get("Aestrin", 0)),
    }
    rows = [
      ("principal", "player_principal", "tip_principal"),
      ("conversion_rate", "conversion_rate", "tip_conversion"),
      ("mass_limit", "weight_limit", "tip_weight"),
      ("volume_limit", "volume_limit", "tip_volume"),
      ("min_profit", "min_profit", "tip_min_profit"),
      ("alankh_rep", "alankh_rep", None),
      ("emerald_rep", "emerald_rep", None),
      ("aestrin_rep", "aestrin_rep", None),
    ]
    self.player_labels = {}
    self.player_entries = {}
    for row_idx, (var_key, label_key, tip_key) in enumerate(rows):
      lbl = ttk.Label(self.player_frame)
      lbl.grid(row=row_idx, column=0, sticky="w", pady=2)
      self.player_labels[label_key] = lbl
      entry = ttk.Entry(self.player_frame, textvariable=self.input_vars[var_key], width=15)
      entry.grid(row=row_idx, column=1, sticky="ew", pady=2)
      self.player_entries[var_key] = entry
      if tip_key:
        create_tooltip(entry, lambda k=tip_key: self.translator.t(k))

    self.use_live_currency_var = tk.BooleanVar(value=True)
    self.use_live_currency_cb = ttk.Checkbutton(
      self.player_frame, variable=self.use_live_currency_var, command=self.on_live_currency_toggle,
    )
    self.use_live_currency_cb.grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 2))

    self.simulate_principal_var = tk.BooleanVar(value=False)
    self.simulate_principal_cb = ttk.Checkbutton(
      self.player_frame, variable=self.simulate_principal_var, command=self.on_simulate_principal_toggle,
    )
    self.simulate_principal_cb.grid(row=9, column=0, columnspan=2, sticky="w", pady=(0, 2))

    self.update_values_btn = ttk.Button(self.player_frame, command=self._apply_inputs_and_refresh)
    self.update_values_btn.grid(row=10, column=0, columnspan=2, pady=(4, 2))

  def _build_right_panels(self, parent):
    right = ttk.Frame(parent)
    right.grid(row=0, column=1, sticky="nsew")
    right.grid_columnconfigure(0, weight=1)
    right.grid_rowconfigure(0, weight=1)

    self.group_frame = ttk.LabelFrame(right, padding="5")
    self.group_frame.grid(row=0, column=0, sticky="nsew")
    self.group_frame.grid_columnconfigure(0, weight=1)
    self.group_frame.grid_columnconfigure(1, weight=1)

    start_box = ttk.Frame(self.group_frame, padding="5", relief="solid", borderwidth=1)
    start_box.grid(row=0, column=0, sticky="nsew", padx=4, pady=2)
    end_box = ttk.Frame(self.group_frame, padding="5", relief="solid", borderwidth=1)
    end_box.grid(row=0, column=1, sticky="nsew", padx=4, pady=2)

    self.start_groups_label, self.start_group_vars = self._create_group_checkboxes(start_box)
    self.end_groups_label, self.end_group_vars = self._create_group_checkboxes(end_box)

    self.live_frame = ttk.LabelFrame(right, padding="5")
    self.live_frame.grid(row=1, column=0, sticky="ew", pady=(6, 0))
    self.live_lines = []
    for idx in range(4):
      lbl = ttk.Label(self.live_frame, anchor="w")
      lbl.grid(row=idx, column=0, sticky="w")
      self.live_lines.append(lbl)

    ttk.Label(right, text=f"v{__version__}", font=("Arial", 9, "italic")).grid(
      row=2, column=0, sticky="w", pady=(3, 0)
    )

  def _create_group_checkboxes(self, parent):
    header = ttk.Label(parent)
    header.grid(row=0, column=0, columnspan=2, sticky="w", padx=3, pady=3)
    vars_dict = {name: tk.IntVar(value=1 if name == "Al'Ankh" else 0) for name in ISLAND_NAMES}
    half = (len(ISLAND_NAMES) + 1) // 2
    for idx, (name, var) in enumerate(vars_dict.items()):
      ttk.Checkbutton(parent, text=name, variable=var, command=self.update_chart).grid(
        row=(idx % half) + 1, column=idx // half, sticky="w", padx=8, pady=2
      )
    return header, vars_dict

  def _build_tables(self):
    self.notebook = ttk.Notebook(self.root)
    self.notebook.grid(row=2, column=0, sticky="nsew", padx=10, pady=8)
    self._build_trade_tab()
    self._build_circular_tab()

  def _build_trade_tab(self):
    self.trade_tab = ttk.Frame(self.notebook, padding="8")
    self.notebook.add(self.trade_tab, text="")
    self.trade_tab.grid_columnconfigure(0, weight=1)
    self.trade_tab.grid_rowconfigure(0, weight=1)

    self.tree = ttk.Treeview(self.trade_tab, columns=TRADE_COLUMNS, show="headings")
    for tag_name, color in TREE_TAGS.items():
      self.tree.tag_configure(tag_name, foreground=color)
    for col in TRADE_COLUMNS:
      self.tree.column(col, width=TRADE_COL_WIDTHS.get(col, 80), anchor="center")
    self.tree.grid(row=0, column=0, sticky="nsew")

    scrollbar = ttk.Scrollbar(self.trade_tab, orient="vertical", command=self.tree.yview)
    self.tree.configure(yscroll=scrollbar.set)
    scrollbar.grid(row=0, column=1, sticky="ns")
    self.tree.bind("<MouseWheel>", lambda e: self._on_mouse_wheel(e, self.tree))

    self.single_sort_var = tk.BooleanVar(value=True)
    self.single_sort_cb = ttk.Checkbutton(
      self.trade_tab, variable=self.single_sort_var, command=self._on_sort_mode_toggle,
    )
    self.single_sort_cb.grid(row=1, column=0, sticky="w", pady=(4, 0))

    self.best_deals_label = ttk.Label(self.trade_tab, anchor="w", wraplength=1000)
    self.best_deals_label.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0))

  def _build_circular_tab(self):
    self.circular_tab = ttk.Frame(self.notebook, padding="8")
    self.notebook.add(self.circular_tab, text="")
    self.circular_tab.grid_columnconfigure(0, weight=1)
    self.circular_tab.grid_rowconfigure(1, weight=1)

    self.circular_controls = ttk.LabelFrame(self.circular_tab, padding="5")
    self.circular_controls.grid(row=0, column=0, sticky="ew", pady=(0, 6))
    self.circular_controls.columnconfigure(1, weight=1)
    self.circular_controls.columnconfigure(5, weight=1)

    self.origin_label = ttk.Label(self.circular_controls)
    self.origin_label.grid(row=0, column=0, sticky="w", padx=(0, 5))
    self.origin_market_var = tk.StringVar()
    self.origin_combo = ttk.Combobox(
      self.circular_controls, textvariable=self.origin_market_var, state="readonly", width=24,
    )
    self.origin_combo.grid(row=0, column=1, sticky="ew", padx=(0, 8))
    self.origin_combo.bind("<<ComboboxSelected>>", lambda _e: self._sync_principal_widget())

    self.cities_label = ttk.Label(self.circular_controls)
    self.cities_label.grid(row=0, column=2, sticky="w", padx=(0, 5))
    self.city_limit_var = tk.StringVar(value="4")
    ttk.Entry(self.circular_controls, textvariable=self.city_limit_var, width=5).grid(
      row=0, column=3, sticky="w", padx=(0, 8)
    )

    self.unlimited_cities_var = tk.BooleanVar(value=True)
    self.unlimited_cb = ttk.Checkbutton(self.circular_controls, variable=self.unlimited_cities_var)
    self.unlimited_cb.grid(row=0, column=4, sticky="w", padx=(0, 8))

    self.cargo_only_var = tk.BooleanVar(value=False)
    self.cargo_only_cb = ttk.Checkbutton(
      self.circular_controls, variable=self.cargo_only_var, command=self.update_origin_options,
    )
    self.cargo_only_cb.grid(row=0, column=5, sticky="w")

    self.calc_routes_btn = ttk.Button(self.circular_controls, command=self.update_circular_chart)
    self.calc_routes_btn.grid(row=0, column=6, sticky="e", padx=(8, 0))

    self.circular_tree = ttk.Treeview(
      self.circular_tab, columns=CIRCULAR_COLUMNS, show="tree headings",
    )
    self.circular_tree.column("#0", width=110, anchor="w")
    for col in CIRCULAR_COLUMNS:
      self.circular_tree.column(col, width=105 if col in ("From", "To") else 78, anchor="center")
    self.circular_tree.tag_configure("route-summary", font=("TkDefaultFont", 9, "bold"))
    self.circular_tree.tag_configure("route-leg", foreground="#444444")
    self.circular_tree.grid(row=1, column=0, sticky="nsew")
    self.circular_tree.bind("<MouseWheel>", lambda e: self._on_mouse_wheel(e, self.circular_tree))

    self.auto_update_best_var = tk.BooleanVar(value=True)
    self.auto_update_best_cb = ttk.Checkbutton(
      self.circular_tab, variable=self.auto_update_best_var, command=self.refresh_circular_values,
    )
    self.auto_update_best_cb.grid(row=2, column=0, sticky="w", pady=(4, 0))

    self.circular_status_label = ttk.Label(self.circular_tab)
    self.circular_status_label.grid(row=3, column=0, sticky="ew", pady=(4, 0))

    self.circular_wind_note_label = ttk.Label(
      self.circular_tab, foreground="#555555", font=("TkDefaultFont", 8, "italic"),
    )
    self.circular_wind_note_label.grid(row=4, column=0, sticky="ew", pady=(2, 0))

  def _on_mouse_wheel(self, event, tree):
    tree.yview_scroll(-5 if event.delta > 0 else 5, "units")

  def _on_language_change(self, _event=None):
    self.translator.set_language(self.lang_var.get())
    self.apply_language()

  def apply_language(self):
    t = self.translator.t
    self.root.title(t("app_title"))
    self.scan_button.config(text=t("scan_button"))
    self.lang_label.config(text=t("language_label"))
    self.player_frame.config(text=t("player_inputs"))
    for key, lbl in self.player_labels.items():
      lbl.config(text=t(key))
    self.use_live_currency_cb.config(text=t("use_live_currency"))
    self.simulate_principal_cb.config(text=t("simulate_principal"))
    self.update_values_btn.config(text=t("update_values"))
    self.group_frame.config(text=t("select_groups"))
    self.start_groups_label.config(text=t("start_groups"))
    self.end_groups_label.config(text=t("end_groups"))
    self.live_frame.config(text=t("live_state_frame"))
    self.notebook.tab(self.trade_tab, text=t("tab_opportunities"))
    self.notebook.tab(self.circular_tab, text=t("tab_circular"))
    self.single_sort_cb.config(text=t("single_sort"))
    self.circular_controls.config(text=t("circular_settings"))
    self.origin_label.config(text=t("origin_city"))
    self.cities_label.config(text=t("cities_per_route"))
    self.unlimited_cb.config(text=t("continue_profitable"))
    self.cargo_only_cb.config(text=t("only_cargo_transport"))
    self.calc_routes_btn.config(text=t("calculate_routes"))
    self.auto_update_best_cb.config(text=t("auto_update_legs"))
    self.circular_wind_note_label.config(text=t("circular_wind_note"))
    self.update_column_headers()
    self.update_circular_column_headers()
    self._refresh_live_panel()
    self._update_best_deals_banner()
    if not self.markets:
      self.circular_status_label.config(text=t("circular_waiting"))

  def _refresh_live_panel(self):
    if self.live_handles is None:
      if self.live_sanity_error:
        msg = self.translator.t("live_state_sanity_failed", details=self.live_sanity_error)
      else:
        msg = self.translator.t("live_state_waiting" if not self.markets else "live_state_unavailable")
      self.live_lines[0].config(text=msg)
      for lbl in self.live_lines[1:]:
        lbl.config(text="")
      return
    lines = format_live_lines(
      self.translator, self.player.currency_state,
      self.player.reputation_levels, self.player.reputation_points,
    )
    for lbl, text in zip(self.live_lines, lines):
      lbl.config(text=text)

  def _active_origin_currency(self):
    origin_name = self.origin_market_var.get()
    match = next((m for m in self.markets if m.name == origin_name), None)
    if match is not None:
      return match.currency_index
    groups = set(self.get_selected_groups(self.start_group_vars))
    first = next((m for m in self.markets if self.island_groups.get_group(m.name) in groups), None)
    return first.currency_index if first is not None else CURRENCY_LIONS

  def _sync_principal_widget(self):
    auto_money = self.player.use_live_currency and not self.player.simulate_principal
    entry = self.player_entries["principal"]
    if auto_money:
      live_val = int(self.player.principal_for(self._active_origin_currency()))
      self.input_vars["principal"].set(str(live_val))
      entry.config(state="readonly")
    else:
      entry.config(state="normal")

  def _sync_live_state(self):
    if self.live_handles is None:
      return
    try:
      snap = read_live_player_snapshot(self.pm, self.live_handles)
    except Exception:
      return
    issues = validate_live_snapshot(snap)
    if issues:
      self.live_handles = None
      self.live_sanity_error = "; ".join(issues)
      self.player.use_live_currency = False
      self._sync_principal_widget()
      self._refresh_live_panel()
      return
    self.live_sanity_error = None
    self.player.apply_live_state(
      snap.raw_rates, snap.exchange_fee, snap.balances, snap.reputation_points,
    )
    self.player.use_live_currency = self.use_live_currency_var.get()
    self.player.simulate_principal = self.simulate_principal_var.get()
    self.input_vars["alankh_rep"].set(str(snap.reputation_levels["Al'Ankh"]))
    self.input_vars["emerald_rep"].set(str(snap.reputation_levels["Emerald Arch"]))
    self.input_vars["aestrin_rep"].set(str(snap.reputation_levels["Aestrin"]))
    self._sync_principal_widget()
    self._refresh_live_panel()

  def scan_game(self):
    self.status_label.config(text=self.translator.t("scanning_markets"))
    self.root.update_idletasks()
    self.markets.clear()
    self.live_sanity_error = None
    try:
      found = scan_markets(self.pm, self.products, self.island_groups)
    except (OSError, ValueError) as exc:
      self.status_label.config(text=self.translator.t("scan_error", error=exc))
      return []
    issues = validate_markets(found, expected_count=EXPECTED_MARKET_COUNT)
    if issues:
      self.live_handles = None
      self.status_label.config(
        text=self.translator.t(
          "scan_sanity_failed",
          details="; ".join(issues),
          version=TESTED_SAILWIND_VERSION,
        )
      )
      self._refresh_live_panel()
      return []
    self.markets.extend(found)
    self.live_handles = scan_live_player_addresses(self.pm)
    self._sync_live_state()
    self.status_label.config(text=self.translator.t("markets_found", count=len(self.markets)))
    self.update_chart()
    return self.markets

  def on_live_currency_toggle(self):
    self.player.use_live_currency = self.use_live_currency_var.get() and self.live_handles is not None
    self._sync_principal_widget()
    self.update_chart()
    self.refresh_circular_values()

  def on_simulate_principal_toggle(self):
    self.player.simulate_principal = self.simulate_principal_var.get()
    self._sync_principal_widget()
    self.update_values()
    self.update_chart()
    self.refresh_circular_values()

  def update_values(self):
    try:
      self.player.update(
        float(self.input_vars["principal"].get()),
        float(self.input_vars["conversion_rate"].get()),
        float(self.input_vars["mass_limit"].get()),
        float(self.input_vars["volume_limit"].get()),
        float(self.input_vars["min_profit"].get()),
      )
      reps = {
        "Al'Ankh": int(self.input_vars["alankh_rep"].get()),
        "Emerald Arch": int(self.input_vars["emerald_rep"].get()),
        "Aestrin": int(self.input_vars["aestrin_rep"].get()),
      }
      if any(level < 0 or level > 10 for level in reps.values()):
        raise ValueError("Reputation out of range")
      self.player.reputation_levels.update(reps)
      self.player.use_live_currency = self.use_live_currency_var.get() and self.live_handles is not None
      self.player.simulate_principal = self.simulate_principal_var.get()
    except ValueError:
      pass

  def _apply_inputs_and_refresh(self):
    self.update_values()
    self.update_chart()
    self.refresh_circular_values()

  def get_selected_groups(self, group_vars):
    return [
      f"{name} (Group {idx + 1})" for idx, name in enumerate(ISLAND_NAMES)
      if group_vars[name].get() == 1
    ]

  def update_market_products(self):
    for market in self.markets:
      market.update_products(self.player.conversion_rate_for(market.currency_index))

  def update_chart(self):
    if not self.markets:
      return
    start_groups = self.get_selected_groups(self.start_group_vars)
    end_groups = self.get_selected_groups(self.end_group_vars)
    self.update_market_products()
    routes = generate_trade_routes(start_groups, end_groups, self.player, self.markets, self.island_groups)
    sort_trade_routes(routes, self.sort_state, single_sort=self.single_sort_var.get())
    self.last_trade_routes = routes
    self.tree.delete(*self.tree.get_children())
    show_code = self.player.use_live_currency
    for route in routes:
      tag = get_profit_tag(route["Profit %"], self.profit_settings)
      values = [
        route["Start Market"], route["End Market"], route["Product"], route["Qnty"],
        format_amount(route["$_Buy"], route["Buy Currency"], show_code),
        format_amount(route["$_Sell"], route["Sell Currency"], show_code),
        format_amount(route["$Profit"], route["Buy Currency"], show_code),
        route["Profit %"], route["$/Pound"], route["$/Item"],
      ]
      self.tree.insert("", "end", values=values, tags=(tag,))
    self.update_column_headers()
    self._update_best_deals_banner()
    self.update_origin_options(start_groups)

  def _update_best_deals_banner(self):
    if not self.markets:
      self.best_deals_label.config(text=self.translator.t("best_deals_waiting"))
      return
    text = format_best_deals_text(self.translator, self.last_trade_routes, self.profit_settings)
    self.best_deals_label.config(text=text)

  def _on_sort_mode_toggle(self):
    self.update_column_headers()
    self.update_chart()

  def treeview_sort_column(self, col):
    if self.single_sort_var.get() or col in PRIMARY_SORTABLE:
      if self.sort_state["primary_col"] == col:
        self.sort_state["primary_reverse"] = not self.sort_state["primary_reverse"]
      else:
        self.sort_state["primary_col"] = col
        self.sort_state["primary_reverse"] = False
    elif col in SECONDARY_SORTABLE:
      if self.sort_state["secondary_col"] == col:
        self.sort_state["secondary_reverse"] = not self.sort_state["secondary_reverse"]
      else:
        self.sort_state["secondary_col"] = col
        self.sort_state["secondary_reverse"] = True
    else:
      return
    self.update_chart()

  def update_column_headers(self):
    single = self.single_sort_var.get()
    for col in TRADE_COLUMNS:
      arrow = compute_trade_sort_arrow(col, self.sort_state, single)
      label = self.translator.t(TRADE_COL_KEYS[col]) + arrow
      self.tree.heading(col, text=label, command=lambda c=col: self.treeview_sort_column(c))

  def update_origin_options(self, start_groups=None):
    if not self.markets:
      return
    groups = start_groups if start_groups is not None else self.get_selected_groups(self.start_group_vars)
    cargo_only = self.cargo_only_var.get()
    names = [
      m.name for m in self.markets
      if self.island_groups.get_group(m.name) in groups
      and (not cargo_only or self.island_groups.has_cargo_transport(m.name))
    ]
    self.origin_combo["values"] = names
    if self.origin_market_var.get() not in names:
      self.origin_market_var.set(names[0] if names else "")
    self._sync_principal_widget()

  def update_circular_chart(self):
    if not self.markets:
      return
    self.update_market_products()
    start_groups = self.get_selected_groups(self.start_group_vars)
    end_groups = self.get_selected_groups(self.end_group_vars)
    self.circular_tree.delete(*self.circular_tree.get_children())
    try:
      city_limit = None if self.unlimited_cities_var.get() else max(2, int(self.city_limit_var.get()))
    except ValueError:
      self.circular_status_label.config(text=self.translator.t("circular_invalid_cities"))
      return
    routes = generate_circular_routes(
      start_groups, end_groups, self.origin_market_var.get(), city_limit,
      self.player, self.markets, self.island_groups,
      cargo_transport_only=self.cargo_only_var.get(),
    )
    sort_circular_routes(routes, self.circular_sort_state)
    self.update_circular_column_headers()
    self.circular_rendered.clear()
    for r_idx, route in enumerate(routes, start=1):
      route_id = self.circular_tree.insert(
        "", "end", text=self.translator.t("route_label", index=r_idx),
        values=self._circular_summary_values(route), tags=("route-summary",),
      )
      leg_ids = [
        self.circular_tree.insert(
          route_id, "end", text=self.translator.t("leg_label", index=l_idx),
          values=self._circular_leg_values(leg), tags=("route-leg",),
        )
        for l_idx, leg in enumerate(route["Legs"], start=1)
      ]
      self.circular_tree.item(route_id, open=True)
      self.circular_rendered.append({
        "route": route, "route_id": route_id, "leg_ids": leg_ids,
        "initial_products": [leg["Product"] for leg in route["Legs"]],
      })
    key = "circular_routes_found" if routes else "circular_routes_none"
    self.circular_status_label.config(text=self.translator.t(key, count=len(routes)))

  def _circular_summary_values(self, route):
    show_code = self.player.use_live_currency
    code = route.get("Currency", "")
    return [
      route["Origin"], route["Destination"], route["Cities"], "",
      "", "", "",
      format_amount(route["$Profit"], code, show_code),
      format_amount(route["$Return"], code, show_code),
      route["Distance"], route["Profit/Distance"],
    ]

  def _circular_leg_values(self, leg):
    show_code = self.player.use_live_currency
    return [
      leg["Start Market"], leg["End Market"], "", leg["Product"], leg["Qnty"],
      format_amount(leg["$_Buy"], leg.get("Buy Currency", ""), show_code),
      format_amount(leg["$_Sell"], leg.get("Sell Currency", ""), show_code),
      format_amount(leg["$Profit"], leg.get("Buy Currency", ""), show_code),
      "", "", "",
    ]

  def refresh_circular_values(self):
    if not self.circular_rendered or not self.markets:
      return
    market_by_name = {m.name: m for m in self.markets}
    stale_count = 0
    auto_best = self.auto_update_best_var.get()
    for rendered in self.circular_rendered:
      route = rendered["route"]
      if refresh_circular_route(
          route, rendered["initial_products"], market_by_name,
          self.player, self.island_groups, auto_update_best=auto_best,
      ):
        stale_count += 1
      self.circular_tree.item(rendered["route_id"], values=self._circular_summary_values(route))
      for leg_id, leg in zip(rendered["leg_ids"], route["Legs"]):
        self.circular_tree.item(leg_id, values=self._circular_leg_values(leg))
    key = "circular_routes_updated_stale" if stale_count else "circular_routes_updated"
    self.circular_status_label.config(
      text=self.translator.t(key, count=len(self.circular_rendered), stale=stale_count)
    )

  def circular_treeview_sort_column(self, column):
    if column not in CIRCULAR_SORTABLE:
      return
    if column == self.circular_sort_state["column"]:
      self.circular_sort_state["reverse"] = not self.circular_sort_state["reverse"]
    else:
      self.circular_sort_state["column"] = column
      self.circular_sort_state["reverse"] = True
    self.update_circular_column_headers()
    if not self.circular_rendered:
      return
    self.circular_rendered.sort(
      key=lambda item: circular_sort_value(item["route"], column),
      reverse=self.circular_sort_state["reverse"],
    )
    for index, item in enumerate(self.circular_rendered):
      self.circular_tree.move(item["route_id"], "", index)

  def update_circular_column_headers(self):
    self.circular_tree.heading("#0", text=self.translator.t("col_route_leg"))
    for col in CIRCULAR_COLUMNS:
      heading = self.translator.t(CIRCULAR_COL_KEYS[col])
      if col == self.circular_sort_state["column"]:
        heading += " ▲" if self.circular_sort_state["reverse"] else " ▼"
      self.circular_tree.heading(
        col, text=heading, command=lambda c=col: self.circular_treeview_sort_column(c),
      )

  def update_loop(self):
    self._sync_live_state()
    self.update_market_products()
    self.refresh_circular_values()
    self.update_chart()
    self.root.after(5000, self.update_loop)
