"""Independent reference model of LendingPool v2 (per-tranche terms), used to check the contract.

All amounts are integers in token units with 18 decimals; ratios are basis points, as in the contract.
Each method returns None when the call should succeed, or the revert reason the contract must give.
"""

from dataclasses import dataclass, field

UNIT = 10**18
BPS = 10_000
INITIAL = {1: 12_000, 2: 15_000, 3: 0}
MAINTENANCE = {1: 11_000, 2: 13_000, 3: 0}


@dataclass
class PoolModel:
    price: int = UNIT
    tier: int = 2                     # tier the oracle returns now (unscored wallets get B)
    collateral: int = 0
    debt: int = 0
    required: int = 0                 # sum of tranche * initial bps
    maintenance: int = 0              # sum of tranche * maintenance bps
    last_tier: int = 0
    log: list = field(default_factory=list)

    def value(self, collateral=None):
        return (self.collateral if collateral is None else collateral) * self.price // UNIT

    def state(self):
        return dict(collateral=self.collateral, debt=self.debt, required=self.required,
                    maintenance=self.maintenance, tier_at_borrow=self.last_tier, price=self.price, tier=self.tier)

    def deposit(self, amount):
        self.collateral += amount

    def borrow(self, amount):
        bps = INITIAL[self.tier]
        if bps == 0:
            return "tier cannot borrow"
        new_required = self.required + amount * bps
        if self.value() * BPS < new_required:
            return "insufficient collateral"
        self.debt += amount
        self.required = new_required
        self.maintenance += amount * MAINTENANCE[self.tier]
        self.last_tier = self.tier
        return None

    def withdraw(self, amount):
        if amount > self.collateral:
            return "insufficient collateral"
        remaining = self.collateral - amount
        if self.debt > 0 and self.value(remaining) * BPS < self.required:
            return "unsafe withdrawal"
        self.collateral = remaining
        return None

    def _reduce(self, amount):
        left = self.debt - amount
        if left == 0:
            self.required = self.maintenance = self.last_tier = 0
        else:
            self.required = self.required * left // self.debt
            self.maintenance = self.maintenance * left // self.debt
        self.debt = left

    def repay(self, amount):
        if amount > self.debt:
            return "exceeds debt"
        self._reduce(amount)
        return None

    def liquidate(self, amount):
        if self.debt == 0:
            return "no debt"
        if self.value() * BPS >= self.maintenance:
            return "healthy loan"
        if amount > self.debt // 2:
            return "exceeds close factor"
        seized = amount * 10_500 * UNIT // (BPS * self.price)
        if seized == 0 or seized > self.collateral:
            return "invalid seizure"
        self._reduce(amount)
        self.collateral -= seized
        return None
