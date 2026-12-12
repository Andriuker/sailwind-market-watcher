# Sailwind Market Watcher (v1.4.0 — tested up to Sailwind 1.0.2)

![Market Finder GUI](MarketFinder.png)

> **Fork notice & credits:** This project is a fork of [Weirwindle/sailwind-market-watcher](https://github.com/Weirwindle/sailwind-market-watcher). Full credit for the original concept, memory-scanning approach, and base application goes to [Weirwindle](https://github.com/Weirwindle).

A real-time market and trade route analyzer for **Sailwind** on Windows and Linux (Wine/Proton).

It attaches to the running `Sailwind.exe` process, reads all 32 markets, live currency exchange rates, player balances across all currencies, and regional guild reputation levels directly from memory, and computes optimal single-leg and circular trade routes.

## Compatibility

- Tested up to **Sailwind 1.0.2** (Windows and Linux/Steam Proton).
- Newer game versions (e.g. `1.0.3`, `1.1.0`) are **not** version-blocked and will keep working as long as the in-game memory structures remain compatible.
- Startup and live memory sanity checks validate market count, regions, supplies, exchange rates, balances, and reputation ranges, reporting an explicit warning if a game update changes memory offsets instead of displaying corrupted numbers.

## How to Use

1. Launch Sailwind and load your save.
2. Run `python main.py` from the repository root.
3. Click **Scan For Markets** (or **Escanear mercados** in Spanish).
4. Verify your cargo weight/volume limits and select start/destination regions.
5. Inspect **Trade opportunities** or switch to **Circular routes**.

## Features

- **Live Memory Scan (Windows & Linux/Wine):** Reads all 32 in-game markets (`IslandMarket`), regional currency (`Port.region`), live exchange rates (`CurrencyMarket`), player currency balances (`PlayerGold.currency`), and guild reputation levels (`PlayerReputation.reputation`) with startup and live sanity checks.
- **Multi-Currency Valuation & Auto-Synced Money:** Detects which currency each region uses (`Lions`, `Dragons`, `Crowns`, `Gold`), automatically syncs your real available balance every 5 seconds (with an optional budget simulation toggle), and converts cross-region sell proceeds back to the origin currency using the live exchange rate and fee.
- **Automatic Guild Reputation Discounts:** Converts raw reputation points into guild levels (0-10) for `Al'Ankh`, `Emerald Arch`, and `Aestrin` and applies the 5%-per-level retail purchase discount.
- **Localization (`EN` / `ES`):** Switch between English and Spanish live from the top bar.
- **Profit Analytics:** Percentage profit column, configurable color thresholds, single-column or dual-column sorting, and a Best Deals summary.
- **Circular Route Planner:** Multi-leg non-intersecting circular routes with origin selector, city limit or continue-while-profitable mode, cargo transport market filter, multi-currency conversion across legs, straight-line distance and profit-per-distance metrics (wind and sailing time are not modeled), and dynamic best-product leg refresh.

## Requirements

- Windows, or Linux with Sailwind running under Wine/Proton
- Python 3.9+ with `tkinter`
- Dependencies in `requirements.txt` (`pillow`; `pymem` on Windows, with automatic pure-ctypes fallback)

### Linux / Wine Notes

On Linux, the app locates the Wine/Proton process mapping `Sailwind.exe` and reads `/proc/<pid>/mem`. Ensure your ptrace policy allows same-user reads:

```bash
cat /proc/sys/kernel/yama/ptrace_scope
```

## Running Tests

```bash
pytest
```

## Architecture

- `main.py` — Thin desktop entry point
- `memhack.py` — Cross-platform memory access (Windows `pymem`/ctypes and Linux procfs)
- `sailwind_watcher/config.py` — Runtime configuration, product/island catalogs, reputation thresholds
- `sailwind_watcher/currency.py` — Multi-currency state and exchange-rate math
- `sailwind_watcher/models.py` — `Product`, `Market`, and `Player` domain models
- `sailwind_watcher/scanner.py` — Live Sailwind memory discovery, sanity validation, and O(1) refreshes
- `sailwind_watcher/trading.py` — Trade metrics, sorting, profit tags, and best deals
- `sailwind_watcher/circular.py` — Circular route beam search, geometry checks, and leg refresh
- `sailwind_watcher/i18n.py` — English and Spanish localization
- `sailwind_watcher/gui.py` — Tkinter interface

## License

MIT License. See [LICENSE](LICENSE).
