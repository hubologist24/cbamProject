"""Certificate price feed. MOCK ONLY in the MVP - values come from the `cbam.mock_price_series` rule."""
from datetime import date
from decimal import Decimal

from .calc.engine import RuleSet


class PriceFeed:
    label = "abstract"

    def monthly(self) -> dict[str, Decimal]: ...
    def annual_forecast(self) -> dict[int, Decimal]: ...


class MockPriceFeed(PriceFeed):
    label = "MOCK EU ETS price series (not market data)"

    def __init__(self, rules: RuleSet):
        self.v = rules.get("cbam.mock_price_series", date.today()).value

    def monthly(self):
        return {k: Decimal(str(v)) for k, v in sorted(self.v["monthly"].items())}

    def annual_forecast(self):
        return {int(k): Decimal(str(v)) for k, v in self.v["annual_forecast"].items()}

    def scenarios(self):
        return {k: Decimal(str(v)) for k, v in self.v["scenarios"].items()}


class EUETSPriceFeed(PriceFeed):
    """STUB for P2: real feed (e.g. EEX auction results / Commission-published CBAM certificate price)."""
    label = "EU ETS auction feed"

    def monthly(self):
        raise NotImplementedError("Real EU ETS price API is out of MVP scope (P2)")

    def annual_forecast(self):
        raise NotImplementedError("Real EU ETS price API is out of MVP scope (P2)")
