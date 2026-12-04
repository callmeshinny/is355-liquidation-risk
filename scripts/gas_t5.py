"""T5-01: gas per function x input size x storage state on a fresh Anvil deployment.

ape run gas_t5 --network ethereum:local:foundry
Output: results/runs/gas_anvil_<time>.json (one row per call), converted to results/raw/ by
experiments/chain_to_raw.py. State: new = write to an empty slot, overwrite = slot already non-zero,
clear = non-zero to zero. Estimates are the Week 4 storage-cost estimates (same formulas as gas_batch.py).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from ape import accounts, networks, project
from eth_utils import to_checksum_address

UNIT = 10**18
REPS = 10
BASE, FRESH, UPDATE, COLD, EVENT, TRANSFER = 21000, 22100, 5000, 2100, 1500, 40000


def main():
    provider = networks.active_provider
    if not provider.network.is_dev:
        raise ValueError("Run on the local Foundry network (Anvil)")
    owner, writer, liquidator = accounts.test_accounts[:3]
    borrowers = []
    for _ in range(REPS):                     # fresh funded accounts so every repetition starts empty
        account = accounts.test_accounts.generate_test_account()
        owner.transfer(account, 10 * UNIT)
        borrowers.append(account)
    rows = []

    registered = {("set_score", "new"), ("set_scores_batch", "new"), ("register_model", "new"),
                  ("deposit_collateral", "new"), ("borrow", "new"), ("withdraw_collateral", "overwrite"),
                  ("repay", "overwrite"), ("set_price", "overwrite"), ("liquidate", "overwrite")}

    def log(function, size, state, receipt, estimate, contract):
        # keep only the estimates registered in Week 4; other state variants have no estimate
        rows.append(dict(contract=contract, function=function, input_size=size, state=state,
                         gas_used=receipt.gas_used,
                         estimated_gas=estimate if (function, state) in registered else None,
                         tx=receipt.txn_hash))

    collateral = owner.deploy(project.MockERC20)
    debt = owner.deploy(project.MockERC20)
    price = owner.deploy(project.PriceOracle, UNIT)
    score = owner.deploy(project.ScoreOracle, writer.address)
    pool = owner.deploy(project.LendingPool, collateral.address, debt.address, price.address, score.address,
                        [12000, 15000, 0], [11000, 13000, 0])
    debt.mint(pool, 100_000 * UNIT, sender=owner)
    debt.mint(liquidator, 10_000 * UNIT, sender=owner)
    debt.approve(pool, 2**255, sender=liquidator)

    log("register_model", 1, "new", score.register_model(bytes.fromhex("11" * 32), 1, sender=owner),
        BASE + 2 * FRESH + EVENT, "ScoreOracle")
    next_wallet = 10_000

    def fresh(n):
        nonlocal next_wallet
        out = [to_checksum_address(f"0x{i:040x}") for i in range(next_wallet, next_wallet + n)]
        next_wallet += n
        return out

    # single score writes: new slot, then overwrite of the same wallet
    for _ in range(REPS):
        w = fresh(1)[0]
        log("set_score", 1, "new", score.set_score(w, 2, 1, sender=writer),
            BASE + 3 * FRESH + 2 * COLD + EVENT, "ScoreOracle")
        log("set_score", 1, "overwrite", score.set_score(w, 3, 1, sender=writer),
            BASE + 3 * UPDATE + 2 * COLD + EVENT, "ScoreOracle")
    # batches of 1, 10, 100 wallets: new wallets, then overwrite of the same wallets
    for size in (1, 10, 100):
        for trial in range(REPS):
            ws = fresh(size)
            tiers = [1 + (i + trial) % 3 for i in range(size)]
            log("set_scores_batch", size, "new", score.set_scores_batch(ws, tiers, 1, sender=writer),
                BASE + size * (3 * FRESH + EVENT + 2 * 32 * 16), "ScoreOracle")
            tiers = [1 + (i + trial + 1) % 3 for i in range(size)]
            log("set_scores_batch", size, "overwrite", score.set_scores_batch(ws, tiers, 1, sender=writer),
                BASE + size * (3 * UPDATE + EVENT + 2 * 32 * 16), "ScoreOracle")

    # lending functions, one borrower per repetition
    for b in borrowers:
        score.set_score(b, 2, 1, sender=writer)
        collateral.mint(b, 1_000 * UNIT, sender=owner)
        collateral.approve(pool, 2**255, sender=b)
        debt.approve(pool, 2**255, sender=b)
        log("deposit_collateral", 1, "new", pool.deposit_collateral(150 * UNIT, sender=b),
            BASE + FRESH + TRANSFER + EVENT, "LendingPool")
        log("deposit_collateral", 1, "overwrite", pool.deposit_collateral(15 * UNIT, sender=b),
            BASE + UPDATE + TRANSFER + EVENT, "LendingPool")
        log("borrow", 1, "new", pool.borrow(100 * UNIT, sender=b),
            BASE + 2 * FRESH + 4 * COLD + TRANSFER + EVENT, "LendingPool")
        log("borrow", 1, "overwrite", pool.borrow(5 * UNIT, sender=b),
            BASE + UPDATE + 4 * COLD + TRANSFER + EVENT, "LendingPool")
        log("withdraw_collateral", 1, "overwrite", pool.withdraw_collateral(UNIT, sender=b),
            BASE + UPDATE + 4 * COLD + TRANSFER + EVENT, "LendingPool")
        log("repay", 1, "overwrite", pool.repay(5 * UNIT, sender=b), BASE + UPDATE + TRANSFER + EVENT, "LendingPool")
    log("set_price", 1, "overwrite", price.set_price(7 * UNIT // 10, sender=owner), BASE + UPDATE + EVENT,
        "PriceOracle")
    for b in borrowers:   # collateral 164 x 0.7 = 114.8 < 130% x 100 debt -> liquidatable
        log("liquidate", 1, "overwrite", pool.liquidate(b, 50 * UNIT, sender=liquidator),
            BASE + 2 * UPDATE + 4 * COLD + 2 * TRANSFER + EVENT, "LendingPool")
    log("set_price", 1, "overwrite", price.set_price(UNIT, sender=owner), BASE + UPDATE + EVENT, "PriceOracle")
    for b in borrowers:   # full repay and withdraw clear the position slots
        p = pool.positions(b)
        log("repay", 1, "clear", pool.repay(p.debt, sender=b), BASE + UPDATE + TRANSFER + EVENT, "LendingPool")
        log("withdraw_collateral", 1, "clear", pool.withdraw_collateral(pool.positions(b).collateral, sender=b),
            BASE + UPDATE + TRANSFER + EVENT, "LendingPool")

    started = datetime.now(timezone.utc)
    out = Path(f"results/runs/gas_anvil_{started:%Y%m%d_%H%M}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(network="anvil", anvil_version=provider.web3.client_version,
                                   run_utc=started.isoformat(timespec="seconds"), rows=rows), indent=2) + "\n")
    print(f"{len(rows)} calls measured. Saved {out}")
