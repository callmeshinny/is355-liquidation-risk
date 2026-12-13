"""How many random sequences does it take to find the v1 term inconsistency? (review item C6)

Runs in-process EVM tests with titanoboa (pip install titanoboa hypothesis), no node needed:
    python scripts/invariant_search.py              # about 20 min
    python scripts/invariant_search.py --quick

Two designs of stateful random testing are run against LendingPool v1 (Week 5) and v2 (per-tranche terms):

  random     the design of tests/test_t4_stateful.py: every rule equally likely, amounts drawn uniformly
             (0.25 to 30 tokens), and the contract compared with the reference model after each step.
  invariant  the same rules plus the specification invariant "after a successful borrow or withdrawal the
             collateral value covers R, the sum of each outstanding tranche times the initial ratio of the tier
             it was borrowed under". Tier changes are drawn twice as often, one more rule borrows a share
             (1/4, 1/2 or all) of the headroom the specification allows under the current tier, and one more
             rule withdraws down to the edge of R (one wei below it, or exactly to it).

For each design and contract, several Hypothesis seeds are run without shrinking; we record how many sequences
were generated before the first failure (or the cap). Output: results/final/revision/invariant_search.csv
"""

import argparse
import sys
from pathlib import Path

import boa
import pandas as pd
from hypothesis import HealthCheck, Phase, seed as hseed, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, precondition, rule, run_state_machine_as_test

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from pool_model import BPS, INITIAL, MAINTENANCE, UNIT, PoolModel  # noqa: E402

AMOUNT = st.integers(1, 120).map(lambda k: k * UNIT // 4)
PRICE = st.sampled_from([6_000, 7_500, 8_500, 10_000, 11_500, 13_000])
SRC = {name: boa.load_partial(str(ROOT / "contracts" / f"{name}.vy"))
       for name in ("MockERC20", "PriceOracle", "ScoreOracle", "LendingPool", "LendingPoolV1")}
OWNER, WRITER, BORROWER, LIQUIDATOR = (boa.env.generate_address() for _ in range(4))


class Found(Exception):
    pass


def deploy(version):
    with boa.env.prank(OWNER):
        col, debt = SRC["MockERC20"].deploy(), SRC["MockERC20"].deploy()
        price = SRC["PriceOracle"].deploy(UNIT)
        scores = SRC["ScoreOracle"].deploy(WRITER)
        pool = SRC["LendingPool" if version == "v2" else "LendingPoolV1"].deploy(
            col.address, debt.address, price.address, scores.address, [12000, 15000, 0], [11000, 13000, 0])
        col.mint(BORROWER, 10_000 * UNIT)
        debt.mint(pool.address, 100_000 * UNIT)
        debt.mint(LIQUIDATOR, 10_000 * UNIT)
        scores.register_model(b"\x11" * 32, 1)
    with boa.env.prank(BORROWER):
        col.approve(pool.address, 2**255)
        debt.approve(pool.address, 2**255)
    with boa.env.prank(LIQUIDATOR):
        debt.approve(pool.address, 2**255)
    return pool, price, scores


def call(fn, *args, sender):
    try:
        with boa.env.prank(sender):
            fn(*args)
        return None
    except Exception as e:  # boa raises on revert; keep the reason text
        return str(e)


def machine(version, design, counter):
    contracts = deploy(version)        # deployed once; every sequence starts from this state

    class Seq(RuleBasedStateMachine):
        """self.m is the specification ledger of what the contract actually accepted."""

        def __init__(self):
            super().__init__()
            counter[0] += 1
            self._anchor = boa.env.anchor()
            self._anchor.__enter__()
            self.pool, self.price, self.scores = contracts
            self.m = PoolModel()

        def teardown(self):
            self._anchor.__exit__(None, None, None)

        def expect(self, method, *args):
            m = PoolModel(**{k: v for k, v in vars(self.m).items() if k != "log"})
            return getattr(m, method)(*args)

        def compare(self, expected, got):
            if design == "random" and (expected is None) != (got is None):
                raise Found(f"model {'ok' if expected is None else expected} vs contract "
                            f"{'ok' if got is None else 'revert'}")

        def covered(self, action):
            if design == "invariant" and self.m.debt:
                value = self.pool.positions(BORROWER)[0] * self.m.price // UNIT
                if value * BPS < self.m.required:
                    raise Found(f"after {action}: value*1e4 {value * BPS} < R {self.m.required}")

        def _tier(self, tier):
            call(self.scores.set_score, BORROWER, tier, 1, sender=WRITER)
            self.m.tier = tier

        def _borrow(self, amount):
            expected = self.expect("borrow", amount)
            got = call(self.pool.borrow, amount, sender=BORROWER)
            self.compare(expected, got)
            if got is None:
                self.m.debt += amount
                self.m.required += amount * INITIAL[self.m.tier]
                self.m.maintenance += amount * MAINTENANCE[self.m.tier]
                self.m.last_tier = self.m.tier
                self.covered("borrow")

        def _withdraw(self, amount):
            expected = self.expect("withdraw", amount)
            got = call(self.pool.withdraw_collateral, amount, sender=BORROWER)
            self.compare(expected, got)
            if got is None:
                self.m.collateral -= amount
                self.covered("withdraw")

        @rule(tier=st.sampled_from([1, 2, 3]))
        def set_tier(self, tier):
            self._tier(tier)

        @rule(bps=PRICE)
        def set_price(self, bps):
            call(self.price.set_price, bps * UNIT // 10_000, sender=OWNER)
            self.m.price = bps * UNIT // 10_000

        @rule(amount=AMOUNT)
        def deposit(self, amount):
            if call(self.pool.deposit_collateral, amount, sender=BORROWER) is None:
                self.m.deposit(amount)

        @rule(amount=AMOUNT)
        def borrow(self, amount):
            self._borrow(amount)

        @rule(amount=AMOUNT)
        def withdraw(self, amount):
            self._withdraw(amount)

        @rule(share=st.sampled_from([1, 2, 4]))
        def repay(self, share):
            amount = self.m.debt // share
            if amount and call(self.pool.repay, amount, sender=BORROWER) is None:
                self.m._reduce(amount)

        @rule(share=st.sampled_from([2, 4]))
        def liquidate(self, share):
            amount = max(self.m.debt // share, 1)
            expected = self.expect("liquidate", amount)
            got = call(self.pool.liquidate, BORROWER, amount, sender=LIQUIDATOR)
            self.compare(expected, got)
            if got is None:
                self.m._reduce(amount)
                self.m.collateral = self.pool.positions(BORROWER)[0]

        # ---- extra rules of the invariant design
        @precondition(lambda self: design == "invariant")
        @rule(tier=st.sampled_from([1, 2]))
        def set_tier_again(self, tier):
            self._tier(tier)

        @precondition(lambda self: design == "invariant" and self.m.tier in (1, 2))
        @rule(share=st.sampled_from([4, 2, 1]))
        def borrow_more(self, share):
            # a borrow the specification allows: a share of the headroom left under the current tier
            room = (self.m.value() * BPS - self.m.required) // INITIAL[self.m.tier]
            if room > 0:
                self._borrow(max(room // share, 1))

        @precondition(lambda self: design == "invariant" and self.m.debt > 0)
        @rule(below=st.booleans())
        def withdraw_to_edge(self, below):
            # smallest collateral c with value(c) * BPS >= R; leave c - 1 (spec: revert) or c (spec: ok)
            need = -(-self.m.required * UNIT // (BPS * self.m.price))
            while (need * self.m.price // UNIT) * BPS < self.m.required:
                need += 1
            keep = need - 1 if below else need
            if 0 <= keep < self.m.collateral:
                self._withdraw(self.m.collateral - keep)

    return Seq


def run(version, design, seed, cap):
    counter = [0]
    m = hseed(seed)(machine(version, design, counter))   # fixed seed: the same sequences on every machine
    try:
        run_state_machine_as_test(m, settings=settings(
            max_examples=cap, stateful_step_count=20, deadline=None, database=None,
            phases=[Phase.generate], suppress_health_check=list(HealthCheck)))
        return dict(found=False, sequences=counter[0])
    except Found as e:
        return dict(found=True, sequences=counter[0], message=str(e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    seeds, cap = (range(3), 200) if args.quick else (range(10), 2000)
    rows = []
    for version in ("v1", "v2"):
        for design in ("random", "invariant"):
            for s in seeds:
                r = run(version, design, s, cap)
                rows.append(dict(contract=version, design=design, seed=s, cap=cap, **r))
                print(rows[-1])
    out = ROOT / "results" / "final" / "revision"
    out.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df.to_csv(out / "invariant_search.csv", index=False)
    print(df.groupby(["contract", "design"]).agg(found=("found", "sum"), runs=("found", "size"),
                                                  median_sequences=("sequences", "median")))


if __name__ == "__main__":
    main()
