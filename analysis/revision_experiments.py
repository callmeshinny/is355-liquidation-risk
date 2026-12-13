"""Extra analyses requested in the Week 6 review (C2, C3, C4, protocol ablation, base-model sensitivity).

Reads only results/final/predictions.parquet and the result CSVs written by experiments/run_final.py,
so it runs on any machine in about a minute:
    python analysis/revision_experiments.py

Outputs (results/final/revision/):
    brier_decomposition.csv   C4: Murphy reliability / resolution / uncertainty, plus a constant forecast
    tiers_timing.csv          C2: tiers assigned at decision time (previous borrow of the same wallet)
    policy_revision.csv       C2/C3: label-conditioned and portfolio-wide shocks, buffer sensitivity
    protocol_ablation.csv     common-protocol choices and what they change (immature-label row from
                              experiments/finsurvival_anchor.py, if its output exists)
    base_sensitivity.csv      RQ2/RQ3 with the noPCA model as base instead of noPCA+KS
    revision_meta.json        settings and counts
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from config import CONFIG  # noqa: E402

FINAL = json.loads((ROOT / "configs" / "final.json").read_text(encoding="utf-8"))
POL = FINAL["policy"]
IN = ROOT / "results" / "final"
OUT = IN / "revision"
EPS = 1e-6
DRAWS, SHUFFLES = POL["monte_carlo_draws"], POL["shuffles"]
TIERS = CONFIG["tiers"]


# ------------------------------------------------------------------ tier rule (same as src/step5_tiers.py)
def fixed_thresholds(p, y, min_c_multiple):
    order = np.argsort(p, kind="stable")
    p, y = p[order], y[order].astype(int)
    steps = round(1 / TIERS["grid_step"])
    grid = np.arange(1, steps + 1) / steps
    below = np.searchsorted(p, grid, side="left")
    cumulative = np.r_[0, y.cumsum()]
    positives = cumulative[below]
    rate = y.mean()
    best = None
    for i, a in enumerate(grid):
        n_a = below[i]
        if not n_a or positives[i] / n_a > TIERS["max_A_multiple"] * rate:
            continue
        rate_a = positives[i] / n_a
        for j in range(i + 1, len(grid)):
            n_c = len(p) - below[j]
            pos_c = cumulative[-1] - positives[j]
            if below[j] == n_a or n_c > TIERS["max_C_share"] * len(p) or pos_c < TIERS["min_C_positives"]:
                continue
            if pos_c / n_c < min_c_multiple * rate:
                continue
            ratio = pos_c / n_c / rate_a if rate_a else float("inf")
            key = (ratio, n_a + n_c, -a, -grid[j])
            if best is None or key > best[0]:
                best = key, (float(a), float(grid[j]))
    return best[1] if best else None


def choose_cut(p, y):
    """Fixed rule, then its fallback multiple, then percentiles (as in experiments/run_final.py)."""
    cut = fixed_thresholds(p, y, TIERS["min_C_multiple"])
    if cut is None:
        cut = fixed_thresholds(p, y, TIERS["fallback_C_multiple"])
    if cut is None:
        cut = tuple(float(v) for v in np.quantile(p, TIERS["percentile_cutoffs"]))
    return cut


def assign(p, cut):
    return np.select([p < cut[0], p >= cut[1]], [1, 3], default=2)


# ------------------------------------------------------------------ C4: Murphy decomposition
def murphy(y, p):
    """Brier = reliability - resolution + uncertainty, bins = distinct forecast values (exact)."""
    frame = pd.DataFrame(dict(y=y, p=np.round(p, 12)))
    g = frame.groupby("p").agg(n=("y", "size"), o=("y", "mean")).reset_index()
    base = y.mean()
    rel = float((g.n * (g.p - g.o) ** 2).sum() / len(y))
    res = float((g.n * (g.o - base) ** 2).sum() / len(y))
    unc = float(base * (1 - base))
    brier = float(np.mean((p - y) ** 2))
    ll = float(-np.mean(y * np.log(np.clip(p, EPS, 1)) + (1 - y) * np.log(np.clip(1 - p, EPS, 1))))
    return dict(brier=brier, reliability=rel, resolution=res, uncertainty=unc,
                check=rel - res + unc - brier, log_loss=ll, distinct_values=len(g), mean_prediction=float(p.mean()))


# ------------------------------------------------------------------ policy simulation
def simulate(debt, shocked, initial, maintenance, buffers):
    """Shortfall model of run_final.py, applied to the positions in `shocked`."""
    out = []
    d, c0, m = debt[shocked], debt[shocked] * (initial[shocked] + buffers[shocked]), maintenance[shocked]
    for shock in POL["shocks"]:
        mark = c0 * (1 + shock)
        hit = mark < d * m
        repay = np.minimum(POL["close_factor"] * d[hit], mark[hit] / (1 + POL["bonus"]))
        seized = repay * (1 + POL["bonus"])
        short = np.maximum(d[hit] - repay - (mark[hit] - seized), 0)
        out.append((int(hit.sum()), float(short.sum())))
    return out


def policy_block(scenario, debt, y, tier, buffer_max=POL["buffer_max"], seed=11, shuffles=SHUFFLES,
                 draws=DRAWS, scope=("label_1", "portfolio")):
    """Tiered allocation vs uniform r* and shuffled tiers at equal collateral, common maintenance 110%."""
    rng = np.random.default_rng(seed)
    accepted = tier != 3
    ratio = np.where(tier == 1, POL["tiered"]["A"]["initial"], POL["tiered"]["B"]["initial"])
    target = float((debt[accepted] * ratio[accepted]).sum())
    r_star = target / float(debt[accepted].sum())
    common = np.full(len(debt), POL["common_maintenance"])
    uniform = np.full(len(debt), r_star)
    acc_idx = np.flatnonzero(accepted)
    sims = {(s, p): [] for s in scope for p in ("tiered", "uniform_r_star", "shuffled")}
    for k in range(draws):
        buffers = rng.uniform(0, buffer_max, len(debt)) if buffer_max > 0 else np.zeros(len(debt))
        shuffled = None
        if k < shuffles:
            shuffled = ratio.copy()
            shuffled[acc_idx] = ratio[rng.permutation(acc_idx)]
            shuffled *= target / float((debt[accepted] * shuffled[accepted]).sum())
        for s in scope:
            mask = accepted & (y == 1) if s == "label_1" else accepted
            sims[(s, "tiered")].append(simulate(debt, mask, ratio, common, buffers))
            sims[(s, "uniform_r_star")].append(simulate(debt, mask, uniform, common, buffers))
            if shuffled is not None:
                sims[(s, "shuffled")].append(simulate(debt, mask, shuffled, common, buffers))
    rows = []
    for (s, p), runs in sims.items():
        arr = np.array(runs)
        mask = accepted & (y == 1) if s == "label_1" else accepted
        for i, shock in enumerate(POL["shocks"]):
            rows.append(dict(scenario=scenario, shock_scope=s, policy=p, shock=shock, buffer_max=buffer_max,
                             draws=len(runs), shocked_positions=int(mask.sum()), accepted=int(accepted.sum()),
                             acceptance_rate=float(accepted.mean()), r_star=r_star, required_collateral_usd=target,
                             breaches_mean=float(arr[:, i, 0].mean()),
                             shortfall_usd_mean=float(arr[:, i, 1].mean()),
                             shortfall_usd_p2_5=float(np.percentile(arr[:, i, 1], 2.5)),
                             shortfall_usd_p97_5=float(np.percentile(arr[:, i, 1], 97.5))))
    return rows


def tier_table(scenario, tier, y, debt, wallet):
    rows = []
    for k, name in ((1, "A"), (2, "B"), (3, "C")):
        m = tier == k
        rows.append(dict(scenario=scenario, tier=name, n_observations=int(m.sum()), share=float(m.mean()),
                         n_wallets=int(pd.Series(wallet[m]).nunique()), n_label_1=int(y[m].sum()),
                         rate=float(y[m].mean()) if m.any() else None,
                         debt_share=float(debt[m].sum() / debt.sum()),
                         liquidated_debt_share=float(debt[m & (y == 1)].sum() / debt[y == 1].sum())))
    return rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pred = pd.read_parquet(IN / "predictions.parquet")
    pred["issued_at"] = pd.to_datetime(pred.issued_at, utc=True)
    meta = json.loads((IN / "run_meta.json").read_text(encoding="utf-8"))
    test = pred[pred.split == "test"].reset_index(drop=True)
    val = pred[pred.split == "val"].reset_index(drop=True)
    y = test.label.to_numpy()
    tier_obs = test.tier.map({"A": 1, "B": 2, "C": 3}).to_numpy()

    # ---------------- C4
    rows = []
    const = np.full(len(y), y.mean())
    for name, p in (("static", test.p_static), ("quarterly_update", test.p_quarterly_update),
                    ("past_rate", test.p_past_rate), ("constant_test_rate", const)):
        rows.append(dict(method=name, period="overall", **murphy(y, np.asarray(p, float))))
    q = test.issued_at.dt.tz_localize(None).dt.to_period("Q").astype(str).to_numpy()
    for qq in sorted(set(q)):
        m = q == qq
        for name, p in (("static", test.p_static), ("quarterly_update", test.p_quarterly_update),
                        ("past_rate", test.p_past_rate)):
            rows.append(dict(method=name, period=qq, **murphy(y[m], np.asarray(p, float)[m])))
        rows.append(dict(method="constant_test_rate", period=qq, **murphy(y[m], np.full(m.sum(), y[m].mean()))))
    pd.DataFrame(rows).to_csv(OUT / "brier_decomposition.csv", index=False)
    print(pd.DataFrame(rows).query("period == 'overall'").round(5).to_string(index=False))

    # ---------------- C2: tier at decision time = tier of the same wallet's previous scored borrow
    # strictly earlier borrows only: a borrow in the same second cannot see its neighbour's score
    left = test[["obs_id", "wallet", "issued_at"]].assign(wallet=test.wallet.astype(str)).sort_values("issued_at")
    right = pred[["wallet", "issued_at", "tier"]].assign(wallet=pred.wallet.astype(str)) \
        .rename(columns={"tier": "prev_tier", "issued_at": "prev_time"}).sort_values("prev_time")
    lag = pd.merge_asof(left, right, left_on="issued_at", right_on="prev_time", by="wallet",
                        allow_exact_matches=False, direction="backward").set_index("obs_id").loc[test.obs_id]
    is_new = lag.prev_tier.isna().to_numpy()
    gap_days = ((lag.issued_at - lag.prev_time).dt.total_seconds() / 86400).to_numpy()
    tier_lag = lag.prev_tier.fillna("B").map({"A": 1, "B": 2, "C": 3}).to_numpy()
    debt = test.amount_usd.to_numpy(float)
    priced = np.isfinite(debt) & (debt > 0)
    wallet = test.wallet.astype(str).to_numpy()
    trows = tier_table("per_observation", tier_obs[priced], y[priced], debt[priced], wallet[priced])
    trows += tier_table("decision_time_previous_borrow", tier_lag[priced], y[priced], debt[priced], wallet[priced])
    # wallet maximum over the test period (common-protocol choice, for the ablation)
    wmax = pd.Series(test.p_static.to_numpy()).groupby(wallet).transform("max").to_numpy()
    cut = (meta["tau_A"], meta["tau_C"])
    tier_wmax = assign(wmax, cut)
    trows += tier_table("wallet_max_over_test", tier_wmax[priced], y[priced], debt[priced], wallet[priced])
    tiers_timing = pd.DataFrame(trows)
    agree = float((tier_lag == tier_obs).mean())
    tiers_timing.to_csv(OUT / "tiers_timing.csv", index=False)
    print(tiers_timing.round(4).to_string(index=False))

    # ---------------- C2 + C3 policies, and buffer sensitivity
    d, yy = debt[priced], y[priced]
    prow = []
    prow += policy_block("per_observation", d, yy, tier_obs[priced])
    prow += policy_block("decision_time_previous_borrow", d, yy, tier_lag[priced])
    for bmax in (0.0, 0.1, 0.4):
        prow += policy_block("per_observation", d, yy, tier_obs[priced], buffer_max=bmax)
    policy = pd.DataFrame(prow)
    policy.to_csv(OUT / "policy_revision.csv", index=False)
    print(policy.query("shock == -0.3")[["scenario", "shock_scope", "policy", "buffer_max", "r_star",
                                          "breaches_mean", "shortfall_usd_mean"]].round(3).to_string(index=False))

    # ---------------- base-model sensitivity: noPCA instead of noPCA+KS
    cal = (val.used_for == "calibration").to_numpy()
    yv = val.label.to_numpy()
    srows = []
    for base in ("score_O_XGB", "score_B_XGB_noPCA"):
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(val[base][cal], yv[cal])
        pv, pt = iso.predict(val[base]), iso.predict(test[base])
        c = choose_cut(pv[~cal], yv[~cal])
        t = assign(pt, c)
        for k, name in ((1, "A"), (2, "B"), (3, "C")):
            m = t == k
            srows.append(dict(base=base, kind="tier", item=name, tau_A=c[0], tau_C=c[1], share=float(m.mean()),
                              n_label_1=int(y[m].sum()), rate=float(y[m].mean())))
        srows.append(dict(base=base, kind="calibration", item="brier_static", value=float(np.mean((pt - y) ** 2))))
        pb = pd.DataFrame(policy_block("base_" + base, d, yy, t[priced], 
                                       scope=("label_1",)))
        for r in pb.query("shock == -0.3").itertuples():
            srows.append(dict(base=base, kind="policy_-30%", item=r.policy, value=r.shortfall_usd_mean,
                              breaches=r.breaches_mean, r_star=r.r_star))
    pd.DataFrame(srows).to_csv(OUT / "base_sensitivity.csv", index=False)
    print(pd.DataFrame(srows).round(4).to_string(index=False))

    # ---------------- protocol ablation (common choices vs time-consistent choices)
    old = pd.read_csv(IN / "policy_results.csv")
    seeds = pd.read_csv(IN / "rq1_seed_runs.csv")
    diffs = pd.read_csv(IN / "differences.csv")
    abl = []
    piv = seeds.pivot(index="seed", columns="method", values="test_auc")
    for name, a, b in (("noPCA - PCA", "B_XGB_noPCA", "B_XGB"), ("noPCA+KS - noPCA", "O_XGB", "B_XGB_noPCA")):
        dd = piv[a] - piv[b]
        w = diffs[(diffs.comparison == f"ROC-AUC: {name}") & diffs.unit.str.startswith("wallet")].iloc[0]
        abl.append(dict(choice="intervals over seeds only", item=f"ROC-AUC {name}",
                        common=f"{dd.mean():.3f} +/- {1.96 * dd.std(ddof=1):.3f} (seed)",
                        time_consistent=f"{w.estimate:.3f} [{w.ci_low:.3f}, {w.ci_high:.3f}] (wallet)"))
    tw = tiers_timing.set_index(["scenario", "tier"])
    for t_ in ("A", "C"):
        abl.append(dict(choice="tier = wallet maximum over the test period", item=f"tier {t_} share / rate",
                        common=f"{tw.loc[('wallet_max_over_test', t_), 'share']:.3f} / "
                               f"{tw.loc[('wallet_max_over_test', t_), 'rate']:.4f}",
                        time_consistent=f"{tw.loc[('per_observation', t_), 'share']:.3f} / "
                                        f"{tw.loc[('per_observation', t_), 'rate']:.4f}"))
    o = old[old.shock == -0.3].set_index("policy")
    abl.append(dict(choice="policies compared at unequal collateral", item="required collateral (bn USD)",
                    common=f"tiered {o.loc['tiered_full_policy', 'required_collateral_usd'] / 1e9:.1f} vs uniform 125% "
                           f"{o.loc['uniform_125_all', 'required_collateral_usd'] / 1e9:.1f}",
                    time_consistent=f"tiered {o.loc['tiered_allocation', 'required_collateral_usd'] / 1e9:.1f} vs r* "
                                    f"{o.loc['uniform_equal_collateral', 'required_collateral_usd'] / 1e9:.1f}"))
    abl.append(dict(choice="policies compared at unequal collateral", item="shortfall at -30% (M USD)",
                    common=f"tiered {o.loc['tiered_full_policy', 'shortfall_usd_mean'] / 1e6:.2f} vs uniform 125% "
                           f"{o.loc['uniform_125_all', 'shortfall_usd_mean'] / 1e6:.2f} (incl. rejection)",
                    time_consistent=f"tiered {o.loc['tiered_allocation', 'shortfall_usd_mean'] / 1e6:.2f} vs r* "
                                    f"{o.loc['uniform_equal_collateral', 'shortfall_usd_mean'] / 1e6:.2f} vs shuffled "
                                    f"{o.loc['shuffled_tiers', 'shortfall_usd_mean'] / 1e6:.2f}"))
    anchor = IN / "revision" / "finsurvival_anchor.json"
    if anchor.exists():
        a = json.loads(anchor.read_text(encoding="utf-8"))
        for k, v in a.get("immature_label_ablation", {}).items():
            abl.append(dict(choice="calibration on labels not yet complete", item=k,
                            common=v["common"], time_consistent=v["time_consistent"]))
    pd.DataFrame(abl).to_csv(OUT / "protocol_ablation.csv", index=False)
    print(pd.DataFrame(abl).to_string(index=False))

    meta_out = dict(source="results/final/predictions.parquet", draws=DRAWS, shuffles=SHUFFLES,
                    priced_test_observations=int(priced.sum()),
                    decision_time_rule="tier of the same wallet's previous scored borrow (validation or test); "
                                       "wallets with no earlier scored borrow get tier B",
                    test_observations_without_previous_scored_borrow=int(is_new.sum()),
                    share_without_previous=float(is_new.mean()),
                    days_since_previous_scored_borrow_median=float(np.nanmedian(gap_days)),
                    agreement_previous_vs_own_tier=agree,
                    portfolio_shock_rule="every accepted priced test position is shocked; each is assumed open "
                                         "for the 17.43-day horizon at its borrowed USD amount")
    (OUT / "revision_meta.json").write_text(json.dumps(meta_out, indent=2) + "\n")
    print(json.dumps(meta_out, indent=2))


if __name__ == "__main__":
    main()
