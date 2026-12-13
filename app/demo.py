"""Demo DApp: wallet tier lookup, per-tranche borrowing (LendingPool v2), withdrawal, price drop and liquidation on Anvil.

Start Anvil and deploy first:   anvil --silent &
                                ape run deploy --network ethereum:local:foundry
                                ape run publish_tiers --network ethereum:local:foundry
Then (repo root):               streamlit run app/demo.py
"""

import json
from pathlib import Path

import pandas as pd
import streamlit as st
from ape import accounts, networks, project

UNIT = 10**18
TIER_NAME = {1: "A", 2: "B", 3: "C"}
st.set_page_config(page_title="Risk-tiered lending demo", layout="wide")


@st.cache_resource
def connect():
    context = networks.parse_network_choice("ethereum:local:foundry")
    context.__enter__()                      # keep the connection open for the whole session
    dep = json.loads(Path("deployments/local.json").read_text())
    a = dep["addresses"]
    c = dict(score=project.ScoreOracle.at(a["score"]), pool=project.LendingPool.at(a["pool"]),
             price=project.PriceOracle.at(a["price"]), collateral=project.MockERC20.at(a["collateral"]),
             debt=project.MockERC20.at(a["debt"]))
    owner, oracle, borrower, liquidator = accounts.test_accounts[:4]
    # demo balances: borrower gets collateral, liquidator gets debt tokens to repay
    c["collateral"].mint(borrower, 1_000 * UNIT, sender=owner)
    c["debt"].mint(liquidator, 1_000 * UNIT, sender=owner)
    c["collateral"].approve(c["pool"], 2**255, sender=borrower)
    c["debt"].approve(c["pool"], 2**255, sender=borrower)
    c["debt"].approve(c["pool"], 2**255, sender=liquidator)
    log = []                                 # shared by every browser tab, kept until Streamlit stops
    return dep, c, dict(owner=owner, oracle=oracle, borrower=borrower, liquidator=liquidator), log


dep, c, who, log = connect()


def send(label, call):
    try:
        receipt = call()
    except Exception as error:
        st.error(f"{label} reverted: {getattr(error, 'message', str(error))[:150]}")
        return None
    events = [f"{e.event_name}({', '.join(f'{k}={v}' for k, v in e.event_arguments.items())})"
              for e in receipt.events]
    log.append(dict(action=label, block=receipt.block_number, gas=receipt.gas_used, events="; ".join(events)))
    return receipt


def position(wallet):
    p = c["pool"].positions(wallet)
    return p.collateral / UNIT, p.debt / UNIT, int(p.tier_at_borrow)


def terms(wallet):
    """Per-tranche sums of LendingPool v2: R (initial) and M (maintenance), in token units x 1e4 basis points."""
    p = c["pool"].positions(wallet)
    return p.required / UNIT / 10000, p.maintenance / UNIT / 10000


version = c["score"].model_version()
price = c["price"].price() / UNIT
st.title("Risk-tiered lending on-chain (local demo)")
st.caption(f"Network: Anvil | model version {version} | ScoreOracle {dep['addresses']['score']} | "
           f"LendingPool {dep['addresses']['pool']}")

tab_tier, tab_loan = st.tabs(["1. Wallet tier", "2. Borrow, price drop, liquidation"])

# ---------------- 1. Wallet tier: off-chain score vs on-chain tier ----------------
with tab_tier:
    tiers = pd.read_csv("data/processed/tiers.csv")
    counts = tiers.tier.map(TIER_NAME).value_counts().reindex(["A", "B", "C"]).fillna(0).astype(int)
    left, right = st.columns([2, 1])
    with left:
        wallet = st.text_input("Wallet address", tiers.wallet.iloc[0])
        row = tiers.loc[tiers.wallet.str.lower() == wallet.lower()]
        if row.empty:
            st.warning("Wallet not in tiers.csv")
        else:
            p, tier = float(row.p.iloc[0]), int(row.tier.iloc[0])
            on_chain = int(c["score"].get_tier(wallet))
            m1, m2, m3 = st.columns(3)
            m1.metric("Calibrated P(liquidation in 17.43 days)", f"{p:.2%}")
            m2.metric("Tier in tiers.csv (off-chain)", TIER_NAME[tier])
            m3.metric("Tier on-chain (get_tier)", TIER_NAME[on_chain],
                      "match" if on_chain == tier else "MISMATCH", delta_color="off")
            ratio = {1: "120%", 2: "150%", 3: "not allowed"}[on_chain]
            st.info(f"Collateral needed to borrow with tier {TIER_NAME[on_chain]}: {ratio}")
    with right:
        st.write("Tier counts in tiers.csv")
        st.bar_chart(counts)
    calib = Path("results/pilot_calib.json")
    if calib.exists() and json.loads(calib.read_text()).get("shap_top10"):
        st.write("Top risk factors of the model (mean |SHAP| on 2,000 test loans)")
        shap = pd.Series(json.loads(calib.read_text())["shap_top10"]).sort_values()
        st.bar_chart(shap, horizontal=True)

# ---------------- 2. Borrow, price drop and liquidation (T6-02) ----------------
with tab_loan:
    b = who["borrower"]
    coll, debt_amt, tier_at_borrow = position(b)
    current_tier = int(c["score"].get_tier(b))
    borrow_bps = [c["pool"].borrow_bps(i) for i in range(3)]
    liq_bps = [c["pool"].liquidation_bps(i) for i in range(3)]
    required, maintenance = terms(b)              # value the collateral must cover: R for withdrawals, M for liquidation
    ratio = coll * price / debt_amt if debt_amt else None
    threshold = maintenance / debt_amt if debt_amt else 0
    liquidatable = debt_amt > 0 and coll * price < maintenance

    k = st.columns(5)
    k[0].metric("Borrower tier now", TIER_NAME[current_tier])
    k[1].metric("Collateral (mWETH)", f"{coll:,.2f}")
    k[2].metric("Debt (mUSDC)", f"{debt_amt:,.2f}")
    k[3].metric("Price (USD per mWETH)", f"{price:.2f}")
    k[4].metric("Collateral / debt", f"{ratio:.1%}" if ratio else "-",
                f"liquidation below {threshold:.0%}" if debt_amt else None, delta_color="off")
    if debt_amt:
        (st.error if liquidatable else st.success)(
            "LIQUIDATABLE" if liquidatable else "Healthy loan")
        st.caption(f"Per-tranche terms (v2): withdrawals must keep collateral value >= R = {required:,.2f}; "
                   f"liquidation below M = {maintenance:,.2f}. Minimum collateral at this price: "
                   f"{required / price:,.2f} mWETH.")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.subheader("Oracle")
        new_tier = st.selectbox("Set borrower tier", ["A", "B", "C"], index=1)
        if st.button("set_score (oracle)"):
            send(f"set_score {new_tier}", lambda: c["score"].set_score(
                b, {"A": 1, "B": 2, "C": 3}[new_tier], version, sender=who["oracle"]))
            st.rerun()
    with col2:
        st.subheader("Borrower")
        dep_amt = st.number_input("Deposit collateral", 0.0, 1000.0, 150.0)
        if st.button("deposit_collateral"):
            send(f"deposit {dep_amt}", lambda: c["pool"].deposit_collateral(int(dep_amt * UNIT), sender=b))
            st.rerun()
        bor_amt = st.number_input("Borrow", 0.0, 1000.0, 100.0)
        if st.button("borrow"):
            send(f"borrow {bor_amt}", lambda: c["pool"].borrow(int(bor_amt * UNIT), sender=b))
            st.rerun()
        wd_amt = st.number_input("Withdraw collateral", 0.0, 1000.0, 10.0)
        if st.button("withdraw_collateral"):
            send(f"withdraw {wd_amt}", lambda: c["pool"].withdraw_collateral(int(wd_amt * UNIT), sender=b))
            st.rerun()
        if st.button("repay all") and debt_amt:
            send("repay all", lambda: c["pool"].repay(c["pool"].positions(b).debt, sender=b))
            st.rerun()
    with col3:
        st.subheader("Market and liquidator")
        new_price = st.slider("New price", 0.30, 1.50, float(price), 0.05)
        if st.button("set_price (owner)"):
            send(f"set_price {new_price:.2f}", lambda: c["price"].set_price(int(new_price * UNIT),
                                                                         sender=who["owner"]))
            st.rerun()
        if st.button("liquidate 50% of debt") and debt_amt:
            before = position(b)
            amount = c["pool"].positions(b).debt // 2
            r = send("liquidate", lambda: c["pool"].liquidate(b, amount, sender=who["liquidator"]))
            if r is not None:
                ev = [e for e in r.events if e.event_name == "Liquidated"][0]
                after = position(b)
                st.session_state["check"] = dict(
                    repaid_event=ev.repaid / UNIT, debt_change=before[1] - after[1],
                    seized_event=ev.seized / UNIT, collateral_change=before[0] - after[0],
                    expected_seized=ev.repaid / UNIT * 1.05 / price)
                log[-1]["check"] = st.session_state["check"]
            st.rerun()

    check = st.session_state.get("check") or next((r["check"] for r in reversed(log) if "check" in r), None)
    if check:
        ok = (abs(check["repaid_event"] - check["debt_change"]) < 1e-9
              and abs(check["seized_event"] - check["collateral_change"]) < 1e-9)
        st.subheader("T6-02 check: receipt vs. balances " + ("PASS" if ok else "FAIL"))
        st.table(pd.DataFrame([check]).T.rename(columns={0: "value"}))

    st.subheader("Transaction log")
    if log:
        st.dataframe(pd.DataFrame(log), use_container_width=True)
    if st.button("Save log to results/runs/"):
        from datetime import datetime, timezone
        Path("results/runs").mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = Path(f"results/runs/demo_log_{stamp}.json")
        path.write_text(json.dumps(dict(saved_utc=stamp, log=log, check=check), indent=2, default=str))
        st.success(f"Saved {path}")
