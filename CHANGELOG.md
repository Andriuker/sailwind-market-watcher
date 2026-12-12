# Changelog

## [v1.4.0] - 2026-12-11
### Added
- Linux/Wine memory access via `/proc/<pid>/mem` with mapped executable validation and pure-ctypes Win32 fallback.
- Live memory discovery for player balances across all four currencies (`Lions`, `Dragons`, `Crowns`, `Gold`), live exchange rates with exchange fee, regional buy/sell currency detection (`Port.region`), and automatic guild reputation level detection (`Al'Ankh`, `Emerald Arch`, `Aestrin`).
- Startup and live memory sanity checks (`validate_markets`, `validate_live_snapshot`) that fail explicitly with a clear warning if a future Sailwind update shifts memory offsets, without hard-blocking newer game versions.
- Automatic live money synchronization (5-second refresh) with an optional budget simulation toggle that preserves live regional currencies and exchange rates.
- Multi-currency trade valuation and formatting across both single-leg and circular route tables, with automatic cross-region currency conversion.
- English (`en`) and Spanish (`es`) UI localization with live language switcher and clearer live exchange-rate display.
- Circular trade route planner tab with selectable origin, configurable city limit, non-intersecting route geometry checks, distance and profit-per-distance sorting, explicit disclaimer that wind and sailing time are not accounted for, cargo transport market filter (`cargo_transport_markets`, including `Fort Aestrin` and `Oasis`), and dynamic best-product leg refresh.
- Percentage profit column with configurable color-coding thresholds, single-column sorting toggle, and Best Deals summary banner.
- Regional guild reputation discount inputs (`Al'Ankh`, `Emerald Arch`, `Aestrin`).
- Modular package architecture (`sailwind_watcher/`) and automated `pytest` test suite.

### Changed
- Updated product metadata in `config.json` and verified compatibility up to Sailwind `1.0.2` (including `Coffee` and full tobacco names).
- Capped trade quantity calculations by destination market capacity and excluded placeholder entries.
- Made Pillow optional with native Tkinter `iconbitmap` fallback and suppressed Wine fixme console output.
- Added fork attribution and credits to the upstream repository (`Weirwindle/sailwind-market-watcher`) in `README.md`.

## [v1.3.0] - 2025-10-13
### Added
- Sortable Columns.
    Primary Sort on Origin and Destination Columns
    Secondary Sort on $Profit, $/Pound, and $/Item metrics
- Clean up and refactoring

## [v1.2.0] - 2025-10-12
### Added
- Support the 3 new Al Ankh islands. Old Ankh Town, Mirage Island and Saffron Island
- 2 New tradable items. Salt and Saffron

## [v1.1.0] - 2025-07-02
### Added
- Support for 2 new islands in latest Sailwind version
- 3 new tradeable items

### Fixed
- Fixed Emeralch Arch trades not showing because of a misname
- Removed Unneeded Library PSutil

## [v1.0.0] - 2025-06-29
### Added
- Initial release of Sailwind Market Watcher
- Trade route table and player settings input
