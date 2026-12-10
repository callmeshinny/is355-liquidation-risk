"""RQ4: run the same transaction sequences on LendingPool v1 (Week 5) and v2 (per-tranche terms).

ape run contract_traces --network ethereum:local:foundry
Every scenario starts from the same snapshot (fresh contracts, same balances, same price), so the gas of a
step is compared at the same storage state. For v2 each step is also checked against tests/pool_model.py,
an independent reference calculation. Output: results/final/contract_traces.json and
results/final/contract_gas_v1_v2.csv.
"""

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ape import accounts, chain, networks, project
from ape.exceptions import ContractLogicError

sys.path.insert(0, str(Path("tests").resolve()))
from pool_model import PoolModel  # noqa: E402

UNIT = 10**18
HASH = bytes.fromhex("11" * 32)
OUT = Path("results/final")

# (action, argument); amounts in tokens, prices in USD per collateral token
SCENARIOS = {
    "S1_tier_down_topup_borrow_withdraw": [
        ("tier", 1), ("deposit", 150), ("borrow", 100), ("tier", 2), ("deposit", 10), ("borrow", 1),
        ("withdraw", 38.8),        # leaves 121.2 = 101 x 1.20, the reviewer's counterexample
        ("withdraw", 38.5)],       # leaves 121.5 = 100 x 1.20 + 1 x 1.50
    "S2_stale_score_falls_back_to_B": [
        ("tier", 1), ("age_days", 31), ("deposit", 150), ("borrow", 100), ("borrow", 1)],
    "S3_partial_repay": [
        ("tier", 2), ("deposit", 150), ("borrow", 100), ("repay", 40), ("withdraw", 60), ("withdraw", 1)],
    "S4_liquidation": [
        ("tier", 2), ("deposit", 150), ("borrow", 100), ("price", 0.75), ("liquidate", 50), ("repay", 50)],
    "S5_repay_all_then_reopen": [
        ("tier", 1), ("deposit", 150), ("borrow", 100), ("repay", 100), ("tier", 2), ("borrow", 101),
        ("borrow", 100)],
}


def units(x):
    return int(round(x * 10_000)) * UNIT // 10_000


def main():
    if not networks.active_provider.network.is_dev:
        raise ValueError("Run on the local Foundry network (Anvil)")
    owner, writer, borrower, liquidator = accounts.test_accounts[:4]
    collateral = owner.deploy(project.MockERC20)
    debt = owner.deploy(project.MockERC20)
    price = owner.deploy(project.PriceOracle, UNIT)
    scores = owner.deploy(project.ScoreOracle, writer.address)
    scores.register_model(HASH, 1, sender=owner)
    pools = {}
    for name, ctype in (("v1", project.LendingPoolV1), ("v2", project.LendingPool)):
        pool = owner.deploy(ctype, collateral.address, debt.address, price.address, scores.address,
                            [12000, 15000, 0], [11000, 13000, 0])
        debt.mint(pool, 10_000 * UNIT, sender=owner)
        pools[name] = pool
    collateral.mint(borrower, 10_000 * UNIT, sender=owner)
    debt.mint(liquidator, 10_000 * UNIT, sender=owner)
    debt.mint(borrower, 1_000 * UNIT, sender=owner)        # so that full repayment is always possible
    for pool in pools.values():
        collateral.approve(pool, 2**255, sender=borrower)
        debt.approve(pool, 2**255, sender=borrower)
        debt.approve(pool, 2**255, sender=liquidator)
    start = chain.snapshot()

    traces, gas_rows = [], []
    for version, pool in pools.items():
        for scenario, steps in SCENARIOS.items():
            chain.restore(start)
            start = chain.snapshot()
            model = PoolModel()
            for k, (action, arg) in enumerate(steps, 1):
                before = pool.positions(borrower)
                expected, receipt, reason = None, None, None
                try:
                    if action == "tier":
                        receipt = scores.set_score(borrower, arg, 1, sender=writer)
                        model.tier = arg
                    elif action == "price":
                        receipt = price.set_price(units(arg), sender=owner)
                        model.price = units(arg)
                    elif action == "age_days":
                        chain.mine(timestamp=chain.pending_timestamp + int(arg * 86400))
                        model.tier = scores.get_tier(borrower)          # stale score: oracle returns B
                    elif action == "deposit":
                        model.deposit(units(arg))
                        receipt = pool.deposit_collateral(units(arg), sender=borrower)
                    else:
                        fn = {"borrow": model.borrow, "withdraw": model.withdraw, "repay": model.repay,
                              "liquidate": model.liquidate}[action]
                        expected = fn(units(arg))
                        call = {"borrow": lambda: pool.borrow(units(arg), sender=borrower),
                                "withdraw": lambda: pool.withdraw_collateral(units(arg), sender=borrower),
                                "repay": lambda: pool.repay(units(arg), sender=borrower),
                                "liquidate": lambda: pool.liquidate(borrower, units(arg), sender=liquidator)}[action]
                        receipt = call()
                except ContractLogicError as error:
                    reason = str(error.message if hasattr(error, "message") else error)
                after = pool.positions(borrower)
                row = dict(version=version, scenario=scenario, step=k, action=action, argument=arg,
                           outcome="reverted" if reason else "ok", revert_reason=reason,
                           gas_used=receipt.gas_used if receipt is not None else None,
                           collateral_before=before.collateral / UNIT, debt_before=before.debt / UNIT,
                           collateral_after=after.collateral / UNIT, debt_after=after.debt / UNIT,
                           tier_now=int(scores.get_tier(borrower)))
                if version == "v2":
                    row.update(required_after=after.required / UNIT / 10_000,
                               maintenance_after=after.maintenance / UNIT / 10_000,
                               model_expected="ok" if expected is None else expected,
                               model_matches=(reason is None) == (expected is None)
                               and (reason is None or expected in reason)
                               and (after.collateral, after.debt, after.required, after.maintenance)
                               == (model.collateral, model.debt, model.required, model.maintenance))
                traces.append(row)
                if receipt is not None and action not in ("tier", "price"):
                    gas_rows.append(dict(version=version, scenario=scenario, step=k, function=action,
                                         gas_used=receipt.gas_used))
    OUT.mkdir(parents=True, exist_ok=True)
    meta = dict(run_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                network="Anvil (local Foundry)", chain_id=chain.chain_id,
                conditions="every scenario starts from the same snapshot; same contract bytecode per version, "
                           "same balances, price 1.00 and oracle state; gas is deterministic for a given state",
                policy_bps=dict(initial=[12000, 15000, 0], maintenance=[11000, 13000, 0]))
    (OUT / "contract_traces.json").write_text(json.dumps(dict(meta=meta, steps=traces), indent=2) + "\n")
    with open(OUT / "contract_gas_v1_v2.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(gas_rows[0]))
        w.writeheader()
        w.writerows(gas_rows)
    v2 = [t for t in traces if t["version"] == "v2" and "model_matches" in t]
    print(f"{len(traces)} steps; v2 steps matching the model: {sum(t['model_matches'] for t in v2)}/{len(v2)}")
    for t in traces:
        if t["action"] in ("withdraw", "borrow") and t["scenario"].startswith("S1"):
            print(t["version"], t["step"], t["action"], t["argument"], t["outcome"], t["revert_reason"] or "")


if __name__ == "__main__":
    main()
