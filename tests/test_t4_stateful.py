"""Stateful checks of LendingPool v2: sequences of real transactions compared with an independent model.

Unlike test_borrow_limit_examples (which uses .call and never changes state), every step here is a mined
transaction, so debt, collateral and the per-tranche terms carry over from one step to the next.
"""

import ape
from hypothesis import HealthCheck, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

from conftest import MODEL_HASH, UNIT
from pool_model import PoolModel

AMOUNT = st.integers(1, 120).map(lambda k: k * UNIT // 4)          # 0.25 to 30 tokens
PRICE = st.sampled_from([6_000, 7_500, 8_500, 10_000, 11_500, 13_000])


def contract_state(p):
    s = p.pool.positions(p.borrower)
    return dict(collateral=s.collateral, debt=s.debt, required=s.required, maintenance=s.maintenance,
                tier_at_borrow=s.tier_at_borrow)


def model_state(m):
    s = m.state()
    return {k: s[k] for k in ("collateral", "debt", "required", "maintenance", "tier_at_borrow")}


def test_reviewer_counterexample(protocol):
    """Debt 100 at A (120%) then 1 more at B (150%): the withdrawal floor is 121.5, not 121.2."""
    p = protocol
    p.scores.register_model(MODEL_HASH, 1, sender=p.owner)
    p.scores.set_score(p.borrower, 1, 1, sender=p.writer)
    p.pool.deposit_collateral(150 * UNIT, sender=p.borrower)
    p.pool.borrow(100 * UNIT, sender=p.borrower)
    p.scores.set_score(p.borrower, 2, 1, sender=p.writer)
    p.pool.borrow(1 * UNIT, sender=p.borrower)
    with ape.reverts("unsafe withdrawal"):
        p.pool.withdraw_collateral(150 * UNIT - 1212 * UNIT // 10, sender=p.borrower)
    p.pool.withdraw_collateral(150 * UNIT - 1215 * UNIT // 10, sender=p.borrower)
    assert p.pool.positions(p.borrower).collateral == 1215 * UNIT // 10


def test_full_repay_clears_terms_and_reopens_at_new_tier(protocol):
    p = protocol
    p.scores.register_model(MODEL_HASH, 1, sender=p.owner)
    p.scores.set_score(p.borrower, 1, 1, sender=p.writer)
    p.pool.deposit_collateral(150 * UNIT, sender=p.borrower)
    p.pool.borrow(100 * UNIT, sender=p.borrower)
    p.pool.repay(100 * UNIT, sender=p.borrower)
    s = p.pool.positions(p.borrower)
    assert (s.debt, s.required, s.maintenance, s.tier_at_borrow) == (0, 0, 0, 0)
    p.scores.set_score(p.borrower, 2, 1, sender=p.writer)
    with ape.reverts("insufficient collateral"):
        p.pool.borrow(101 * UNIT, sender=p.borrower)       # B now: 150% of 101 > 150
    p.pool.borrow(100 * UNIT, sender=p.borrower)
    assert p.pool.positions(p.borrower).required == 100 * UNIT * 15_000


def test_random_sequences_match_model(protocol, chain):
    p = protocol
    p.collateral.mint(p.borrower, 10_000 * UNIT, sender=p.owner)
    p.collateral.approve(p.pool, 2**255, sender=p.borrower)
    p.debt.mint(p.liquidator, 10_000 * UNIT, sender=p.owner)
    p.debt.approve(p.pool, 2**255, sender=p.liquidator)
    p.debt.approve(p.pool, 2**255, sender=p.borrower)
    p.scores.register_model(MODEL_HASH, 1, sender=p.owner)
    snap = {"id": chain.snapshot()}

    class Sequence(RuleBasedStateMachine):
        def __init__(self):
            super().__init__()
            chain.restore(snap["id"])            # back to the same initial state for every sequence
            snap["id"] = chain.snapshot()         # a snapshot can be used only once on Anvil
            self.m = PoolModel()

        def send(self, expected, fn, *args):
            if expected is None:
                fn(*args)
            else:
                with ape.reverts(expected):
                    fn(*args)

        @rule(tier=st.sampled_from([1, 2, 3]))
        def set_tier(self, tier):
            p.scores.set_score(p.borrower, tier, 1, sender=p.writer)
            self.m.tier = tier

        @rule(bps=PRICE)
        def set_price(self, bps):
            p.price.set_price(bps * UNIT // 10_000, sender=p.owner)
            self.m.price = bps * UNIT // 10_000

        @rule(amount=AMOUNT)
        def deposit(self, amount):
            p.pool.deposit_collateral(amount, sender=p.borrower)
            self.m.deposit(amount)

        @rule(amount=AMOUNT)
        def borrow(self, amount):
            snap = PoolModel(**{k: v for k, v in vars(self.m).items() if k != "log"})
            self.send(snap.borrow(amount), lambda: p.pool.borrow(amount, sender=p.borrower))
            self.m = snap

        @rule(amount=AMOUNT)
        def withdraw(self, amount):
            snap = PoolModel(**{k: v for k, v in vars(self.m).items() if k != "log"})
            self.send(snap.withdraw(amount), lambda: p.pool.withdraw_collateral(amount, sender=p.borrower))
            self.m = snap

        @rule(share=st.sampled_from([1, 2, 4]))
        def repay(self, share):
            if self.m.debt == 0:
                return
            amount = self.m.debt // share
            snap = PoolModel(**{k: v for k, v in vars(self.m).items() if k != "log"})
            self.send(snap.repay(amount), lambda: p.pool.repay(amount, sender=p.borrower))
            self.m = snap

        @rule(share=st.sampled_from([2, 4]))
        def liquidate(self, share):
            amount = max(self.m.debt // share, 1)
            snap = PoolModel(**{k: v for k, v in vars(self.m).items() if k != "log"})
            self.send(snap.liquidate(amount), lambda: p.pool.liquidate(p.borrower, amount, sender=p.liquidator))
            self.m = snap

        @invariant()
        def same_state(self):
            assert contract_state(p) == model_state(self.m)

        @invariant()
        def terms_are_tranche_weighted(self):
            # required lies between the cheapest and dearest initial ratio of the outstanding debt
            if self.m.debt:
                assert 12_000 * self.m.debt - 4 <= self.m.required <= 15_000 * self.m.debt + 4

    run_state_machine_as_test(Sequence, settings=settings(
        max_examples=25, stateful_step_count=20, deadline=None, derandomize=True,
        suppress_health_check=list(HealthCheck)))
