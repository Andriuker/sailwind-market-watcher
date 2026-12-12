"""Multi-currency balances and exchange rate calculations."""

from dataclasses import dataclass, field

from sailwind_watcher.config import (
  CURRENCY_CROWNS,
  CURRENCY_DRAGONS,
  CURRENCY_GOLD,
  CURRENCY_LIONS,
  CURRENCY_META,
)

DEFAULT_EXCHANGE_FEE = 0.01
# Representative Sailwind currentPrices ratios matching ~34.22 Lions, ~330 Dragons, ~82 Crowns per Gold
DEFAULT_RAW_RATES = (0.17486, 1.68630, 0.41902, 0.00511)


@dataclass
class CurrencyState:
  """Live or configured currency rates, exchange fee, and player balances."""

  raw_rates: tuple = DEFAULT_RAW_RATES
  exchange_fee: float = DEFAULT_EXCHANGE_FEE
  balances: dict = field(default_factory=lambda: {
    CURRENCY_LIONS: 0,
    CURRENCY_DRAGONS: 0,
    CURRENCY_CROWNS: 0,
    CURRENCY_GOLD: 0,
  })

  def rate_vs_gold(self, currency_index):
    """Return units of currency_index per 1 Gold (matches game Currency Exchange)."""
    gold_rate = self.raw_rates[CURRENCY_GOLD]
    if gold_rate <= 0:
      return 1.0
    return self.raw_rates[currency_index] / gold_rate

  def exchange_rate(self, from_currency, to_currency, include_fee=False):
    """Exact game CurrencyMarket.GetExchangeRate(from, to, includeFee)."""
    if from_currency == to_currency:
      return 1.0
    src = self.raw_rates[from_currency]
    if src <= 0:
      return 1.0
    rate = self.raw_rates[to_currency] / src
    if include_fee:
      return rate * (1.0 - self.exchange_fee)
    return rate

  def convert(self, amount, from_currency, to_currency, include_fee=False):
    """Convert an amount from one currency to another."""
    return amount * self.exchange_rate(from_currency, to_currency, include_fee=include_fee)

  def balance_for(self, currency_index):
    """Return player's balance in the given currency index."""
    return self.balances.get(currency_index, 0)

  def code_for(self, currency_index):
    """Return short currency code (L, D, C, G)."""
    return CURRENCY_META.get(currency_index, CURRENCY_META[CURRENCY_LIONS])["code"]
