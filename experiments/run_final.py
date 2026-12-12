"""Final-version experiments for RQ1 to RQ3, following the Week 5 review.

Run from the repository root after src/step1_load.py and src/step2_prepare.py --seed 11:
    python experiments/run_final.py            # about 10 to 15 min on a laptop
    python experiments/run_final.py --quick    # 2 seeds and 50 resamples, to check that it runs

Outputs (results/final/):
    predictions.parquet      one row per validation/test observation: scores, probabilities, tier, label, times
    metrics_by_quarter.csv   RQ1/RQ2 metrics per quarter and overall, with counts
    differences.csv          paired differences with wallet-cluster bootstrap 95% intervals
    tiers.csv                RQ2 tiers: observations, wallets, label-1 observations, rate and interval
    policy_results.csv       RQ3 policies per price shock (simulated collateral requirement and shortfall)
    run_meta.json            windows, counts, cut-offs and settings

Rules: features, early stopping, calibration, tier cut-offs and update windows use only data whose labels are
complete at the time they are used. The test period (from 2022-07-01) was already reported in Week 5, so all
test results here are a retrospective re-analysis.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(ROOT / "src"))
from config import CONFIG  # noqa: E402
from run_ml import COMMON, METHODS, feature_set, fit, load_fin  # noqa: E402
from step5_tiers import assign, fixed_thresholds  # noqa: E402

FINAL = json.loads((ROOT / "configs" / "final.json").read_text(encoding="utf-8"))
OUT = ROOT / "results" / "final"
H = pd.Timedelta(days=CONFIG["label"]["horizon_days"])
TEST_START = pd.Timestamp(FINAL["test_start"], tz="UTC")
VAL_END = TEST_START - H
CAL_SPLIT = pd.Timestamp(FINAL["calibration_tier_split"], tz="UTC")
EPS = 1e-6


# ------------------------------------------------------------------ helpers
def quarter(ts):
    return ts.dt.tz_localize(None).dt.to_period("Q").astype(str)


def brier(y, p):
    return float(np.mean((p - y) ** 2))


def logloss(y, p):
    p = np.clip(p, EPS, 1 - EPS)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


class ClusterBootstrap:
    """Resample wallets with replacement; every observation of a drawn wallet enters with the same weight."""

    def __init__(self, wallets, runs, seed=11):
        codes, uniq = pd.factorize(wallets)
        self.codes, self.n, self.runs = codes, len(uniq), runs
        self.rng = np.random.default_rng(seed)

    def weights(self):
        for _ in range(self.runs):
            counts = np.bincount(self.rng.integers(0, self.n, self.n), minlength=self.n)
            yield counts[self.codes]

    def interval(self, stat):
        vals = [stat(w) for w in self.weights()]
        vals = np.array([v for v in vals if np.isfinite(v)])
        return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5)), len(vals)


def w_auc(y, p, w):
    keep = w > 0
    return roc_auc_score(y[keep], p[keep], sample_weight=w[keep]) if y[keep].min() != y[keep].max() else np.nan


def w_mean(x, w):
    return float(np.sum(x * w) / np.sum(w))


# ------------------------------------------------------------------ main
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    seeds = FINAL["seeds"][:2] if args.quick else FINAL["seeds"]
    runs = 50 if args.quick else FINAL["bootstrap_runs"]
    pol = FINAL["policy"]
    draws, shuffles = (20, 20) if args.quick else (pol["monte_carlo_draws"], pol["shuffles"])
    OUT.mkdir(parents=True, exist_ok=True)
    started = perf_counter()

    frames, all_cols, ks = load_fin()
    for s in frames:
        f = frames[s]
        frames[s] = f.assign(timestamp=pd.to_datetime(f.timestamp, utc=True),
                             user=f.user.astype("string").fillna("id:" + f.id.astype(str)))
    n_val_before = len(frames["val"])
    frames["val"] = frames["val"][frames["val"].timestamp.lt(VAL_END)].reset_index(drop=True)
    meta = dict(date=date.today().isoformat(), **COMMON, seeds=seeds, bootstrap_runs=runs,
                windows=dict(val=[str(frames["val"].timestamp.min()), str(VAL_END)],
                             val_calibration_until=str(CAL_SPLIT), test_from=str(TEST_START)),
                val_rows_removed_for_label_gap=n_val_before - len(frames["val"]),
                n={s: len(f) for s, f in frames.items()},
                label_1={s: int(f.label.sum()) for s, f in frames.items()},
                wallets={s: int(f.user.nunique()) for s, f in frames.items()},
                n_features={m: len(feature_set(METHODS[m][0], all_cols, ks)) for m in FINAL["methods"]})
    print(json.dumps(meta["n"]), json.dumps(meta["n_features"]))

    val, test = frames["val"], frames["test"]
    yv, yt = val.label.to_numpy(), test.label.to_numpy()

    # ---------------- RQ1: three methods x seeds; seed-averaged score per observation
    seed_rows, raw_val, raw_test = [], {}, {}
    for m in FINAL["methods"]:
        sv, st = [], []
        for seed in seeds:
            t0 = perf_counter()
            scores, _, n_feat, _, _ = fit(m, seed, frames, all_cols, ks)
            sv.append(scores["val"]), st.append(scores["test"])
            seed_rows.append(dict(method=m, seed=seed, n_features=n_feat,
                                  test_auc=roc_auc_score(yt, scores["test"]),
                                  test_pr_auc=average_precision_score(yt, scores["test"]),
                                  val_auc=roc_auc_score(yv, scores["val"])))
            print(f"{m} seed {seed}: test AUC {seed_rows[-1]['test_auc']:.4f} ({perf_counter() - t0:.0f}s)")
        raw_val[m], raw_test[m] = np.mean(sv, axis=0), np.mean(st, axis=0)
    pd.DataFrame(seed_rows).assign(**COMMON).to_csv(OUT / "rq1_seed_runs.csv", index=False)

    tq = quarter(test.timestamp).to_numpy()
    quarters = sorted(set(tq))
    wallet_t = test.user.to_numpy()
    metrics = []

    def add(rq, period, method, metric, value, **kw):
        metrics.append(dict(rq=rq, period=period, method=method, metric=metric, value=value, **kw))

    for period in ["overall"] + quarters:
        mask = np.ones(len(test), bool) if period == "overall" else tq == period
        y = yt[mask]
        add("RQ1", period, "data", "n_observations", int(mask.sum()))
        add("RQ1", period, "data", "n_label_1", int(y.sum()))
        add("RQ1", period, "data", "n_wallets", int(pd.Series(wallet_t[mask]).nunique()))
        for m in FINAL["methods"]:
            add("RQ1", period, m, "roc_auc", roc_auc_score(y, raw_test[m][mask]) if 0 < y.sum() < len(y) else None)
            add("RQ1", period, m, "pr_auc", average_precision_score(y, raw_test[m][mask]) if y.sum() else None)
            add("RQ1", period, m, "n_features", meta["n_features"][m])

    boot = ClusterBootstrap(wallet_t, runs)
    month_t = test.timestamp.dt.tz_localize(None).dt.to_period("M").astype(str).to_numpy()
    block = ClusterBootstrap(month_t, runs, seed=12)       # calendar months as time blocks
    diffs = []

    def paired(rq, name, stat, margin=None):
        point = stat(np.ones(len(yt)))
        for b, unit in ((boot, "wallet cluster bootstrap over test observations"),
                        (block, "monthly time-block bootstrap over test observations")):
            lo, hi, k = b.interval(stat)
            row = dict(rq=rq, comparison=name, estimate=point, ci_low=lo, ci_high=hi, resamples=k, unit=unit)
            if margin is not None:
                row.update(margin=margin, non_inferior=bool(lo > -margin))
            diffs.append(row)

    def w_pr(s, w):
        keep = w > 0
        return average_precision_score(yt[keep], s[keep], sample_weight=w[keep])

    pca, nopca, ks_ = raw_test["B_XGB"], raw_test["B_XGB_noPCA"], raw_test["O_XGB"]
    paired("RQ1", "ROC-AUC: noPCA - PCA", lambda w: w_auc(yt, nopca, w) - w_auc(yt, pca, w))
    paired("RQ1", "ROC-AUC: noPCA+KS - noPCA", lambda w: w_auc(yt, ks_, w) - w_auc(yt, nopca, w),
           margin=FINAL["non_inferiority_margin_auc"])
    paired("RQ1", "PR-AUC: noPCA - PCA", lambda w: w_pr(nopca, w) - w_pr(pca, w))
    paired("RQ1", "PR-AUC: noPCA+KS - noPCA", lambda w: w_pr(ks_, w) - w_pr(nopca, w))
    # per-quarter differences with wallet-cluster intervals inside each quarter
    for q in quarters:
        mq = tq == q
        yq, bq = yt[mq], ClusterBootstrap(wallet_t[mq], runs, seed=13)
        for name, a_, b_ in (("ROC-AUC: noPCA - PCA", nopca, pca), ("ROC-AUC: noPCA+KS - noPCA", ks_, nopca)):
            aq, bq_ = a_[mq], b_[mq]
            stat = lambda w, aq=aq, bq_=bq_, yq=yq: w_auc(yq, aq, w) - w_auc(yq, bq_, w)  # noqa: E731
            lo, hi, k = bq.interval(stat)
            add("RQ1", q, name, "difference", stat(np.ones(len(yq))), ci_low=lo, ci_high=hi, resamples=k)

    # ---------------- RQ2: calibration and tiers (base model O_XGB, seed-averaged)
    base_v, base_t = raw_val["O_XGB"], raw_test["O_XGB"]
    cal = val.timestamp.lt(CAL_SPLIT).to_numpy()
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(base_v[cal], yv[cal])
    p_static_v, p_static_t = iso.predict(base_v), iso.predict(base_t)

    # quarterly updates with matured labels only
    pool = pd.DataFrame(dict(t=np.r_[val.timestamp.to_numpy(), test.timestamp.to_numpy()],
                             s=np.r_[base_v, base_t], y=np.r_[yv, yt]))
    pool["t"] = pd.to_datetime(pool.t, utc=True)
    p_roll, p_rate = np.empty(len(test)), np.empty(len(test))
    schedule = []
    for q in quarters:
        start = pd.Period(q, "Q").start_time.tz_localize("UTC")
        hi = start - H
        lo = hi - pd.Timedelta(days=FINAL["update_window_days"])
        win = pool[(pool.t >= lo) & (pool.t < hi)]
        mq = tq == q
        r = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(win.s, win.y)
        p_roll[mq], p_rate[mq] = r.predict(base_t[mq]), win.y.mean()
        schedule.append(dict(quarter=q, update_date=str(start.date()), window_from=str(lo), window_to=str(hi),
                             n=len(win), label_1=int(win.y.sum()), past_rate=float(win.y.mean())))
    probs = {"static": p_static_t, "quarterly_update": p_roll, "past_rate": p_rate}
    for period in ["overall"] + quarters:
        mask = np.ones(len(test), bool) if period == "overall" else tq == period
        for name, p in probs.items():
            add("RQ2", period, name, "brier", brier(yt[mask], p[mask]))
            add("RQ2", period, name, "log_loss", logloss(yt[mask], p[mask]))
            add("RQ2", period, name, "mean_prediction", float(p[mask].mean()))
        add("RQ2", period, "observed", "rate", float(yt[mask].mean()))
    for name in probs:
        per_q = [m["value"] for m in metrics if m["rq"] == "RQ2" and m["method"] == name
                 and m["metric"] == "brier" and m["period"] != "overall"]
        add("RQ2", "mean_of_quarters", name, "brier", float(np.mean(per_q)))
        per_q = [m["value"] for m in metrics if m["rq"] == "RQ2" and m["method"] == name
                 and m["metric"] == "log_loss" and m["period"] not in ("overall", "mean_of_quarters")]
        add("RQ2", "mean_of_quarters", name, "log_loss", float(np.mean(per_q)))
    for a, b in (("quarterly_update", "static"), ("quarterly_update", "past_rate"), ("static", "past_rate")):
        for metric, fn in (("Brier", brier), ("log loss", logloss)):
            pa, pb = probs[a], probs[b]
            point = fn(yt, pa) - fn(yt, pb)
            if metric == "Brier":
                stat = lambda w, pa=pa, pb=pb: w_mean((pa - yt) ** 2 - (pb - yt) ** 2, w)  # noqa: E731
            else:
                la = -(yt * np.log(np.clip(pa, EPS, 1)) + (1 - yt) * np.log(np.clip(1 - pa, EPS, 1)))
                lb = -(yt * np.log(np.clip(pb, EPS, 1)) + (1 - yt) * np.log(np.clip(1 - pb, EPS, 1)))
                stat = lambda w, la=la, lb=lb: w_mean(la - lb, w)  # noqa: E731
            for bs, unit in ((boot, "wallet cluster bootstrap, observation-weighted"),
                             (block, "monthly time-block bootstrap, observation-weighted")):
                lo_, hi_, k = bs.interval(stat)
                diffs.append(dict(rq="RQ2", comparison=f"{metric}: {a} - {b}", estimate=point, ci_low=lo_,
                                  ci_high=hi_, resamples=k, unit=unit))

    # tiers: cut-offs chosen on the second validation part, applied per observation
    tv = pd.DataFrame(dict(p=p_static_v[~cal], label=yv[~cal]))
    cut, _ = fixed_thresholds(tv, CONFIG["tiers"]["min_C_multiple"])
    rule = "fixed"
    if cut is None:
        cut, _ = fixed_thresholds(tv, CONFIG["tiers"]["fallback_C_multiple"])
        rule = "fixed_fallback"
    if cut is None:
        cut = tuple(float(v) for v in np.quantile(tv.p, CONFIG["tiers"]["percentile_cutoffs"]))
        rule = "percentile"
    tier_t = assign(p_static_t, cut)
    tier_v = assign(p_static_v, cut)
    tier_rows = []
    for period in ["overall"] + quarters:
        mask = np.ones(len(test), bool) if period == "overall" else tq == period
        for k, name in ((1, "A"), (2, "B"), (3, "C")):
            m = mask & (tier_t == k)
            n, pos = int(m.sum()), int(yt[m].sum())
            row = dict(period=period, tier=name, n_observations=n, n_wallets=int(pd.Series(wallet_t[m]).nunique()),
                       n_label_1=pos, rate=pos / n if n else None, share=n / mask.sum())
            if n:
                sub = ClusterBootstrap(wallet_t[m], runs if period == "overall" else max(runs // 5, 50))
                ym = yt[m]
                row["ci_low"], row["ci_high"], _ = sub.interval(lambda w, ym=ym: w_mean(ym, w))
            row["evidence"] = "insufficient (fewer than %d label-1 observations)" % FINAL["min_positives_for_tier_claim"] \
                if pos < FINAL["min_positives_for_tier_claim"] else "sufficient"
            tier_rows.append(row)
    pd.DataFrame(tier_rows).to_csv(OUT / "tiers.csv", index=False)

    # ---------------- RQ3: policies on the test period (simulation with stated assumptions)
    amount = test.amountUSD.to_numpy(dtype=float)
    priced = np.isfinite(amount) & (amount > 0)
    debt_all, y_all, tier_all = amount[priced], yt[priced], tier_t[priced]
    accepted = tier_all != 3
    ratio_tier = np.where(tier_all == 1, pol["tiered"]["A"]["initial"], pol["tiered"]["B"]["initial"])
    maint_tier = np.where(tier_all == 1, pol["tiered"]["A"]["maintenance"], pol["tiered"]["B"]["maintenance"])
    r_equal = float((debt_all[accepted] * ratio_tier[accepted]).sum() / debt_all[accepted].sum())
    rng = np.random.default_rng(11)

    def simulate(mask, initial, maintenance, buffers):
        """Stress only the observations that were liquidated within the horizon (label 1)."""
        out = []
        sel = mask & (y_all == 1)
        d, c0 = debt_all[sel], debt_all[sel] * (initial[sel] + buffers[sel])
        for shock in pol["shocks"]:
            mark = c0 * (1 + shock)
            hit = mark < d * maintenance[sel]
            repay = np.minimum(pol["close_factor"] * d[hit], mark[hit] / (1 + pol["bonus"]))
            seized = repay * (1 + pol["bonus"])
            short = np.maximum(d[hit] - repay - (mark[hit] - seized), 0)
            out.append((shock, int(hit.sum()), float(short.sum())))
        return out

    common = np.full(len(debt_all), pol["common_maintenance"])
    policies = {
        "uniform_125_all": (np.ones(len(debt_all), bool), np.full(len(debt_all), pol["uniform"]["initial"]),
                            np.full(len(debt_all), pol["uniform"]["maintenance"])),
        "tiered_full_policy": (accepted, ratio_tier, maint_tier),
        "tiered_allocation": (accepted, ratio_tier, common),
        "uniform_equal_collateral": (accepted, np.full(len(debt_all), r_equal), common),
    }
    for r in pol.get("uniform_sweep", [1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6]):
        policies[f"uniform_sweep_{r:.2f}"] = (accepted, np.full(len(debt_all), r), common)
    target = float((debt_all[accepted] * ratio_tier[accepted]).sum())
    policy_rows = []
    sims = {name: [] for name in list(policies) + ["shuffled_tiers", "shuffled_tiers_unscaled"]}
    shuffled_required = []
    acc_idx = np.flatnonzero(accepted)
    for d_ in range(draws):
        buffers = rng.uniform(0, pol["buffer_max"], len(debt_all))
        for name, (mask, initial, maint) in policies.items():
            sims[name].append(simulate(mask, initial, maint, buffers))
        if d_ < shuffles:
            shuffled = ratio_tier.copy()
            shuffled[acc_idx] = ratio_tier[rng.permutation(acc_idx)]
            raw_total = float((debt_all[accepted] * shuffled[accepted]).sum())
            shuffled_required.append(raw_total)
            sims["shuffled_tiers_unscaled"].append(simulate(accepted, shuffled, common, buffers))
            # rescale so that the total required collateral equals that of the actual tiers
            sims["shuffled_tiers"].append(simulate(accepted, shuffled * (target / raw_total), common, buffers))
    for name, runs_ in sims.items():
        mask, initial = (policies[name][0], policies[name][1]) if name in policies else (accepted, ratio_tier)
        arr = np.array(runs_)  # draws x shocks x 3
        for k, shock in enumerate(pol["shocks"]):
            policy_rows.append(dict(
                policy=name, shock=shock, draws=len(runs_),
                accepted=int(mask.sum()), acceptance_rate=float(mask.mean()),
                rejected_label_1=int(((~mask) & (y_all == 1)).sum()),
                rejected_label_0=int(((~mask) & (y_all == 0)).sum()),
                rejected_debt_usd=float(debt_all[~mask].sum()),
                required_collateral_usd=float(np.mean(shuffled_required)) if name == "shuffled_tiers_unscaled"
                else target if name == "shuffled_tiers" else float((debt_all[mask] * initial[mask]).sum()),
                accepted_label_1=int((mask & (y_all == 1)).sum()),
                hit_threshold_mean=float(arr[:, k, 1].mean()),
                shortfall_usd_mean=float(arr[:, k, 2].mean()),
                shortfall_usd_p2_5=float(np.percentile(arr[:, k, 2], 2.5)),
                shortfall_usd_p97_5=float(np.percentile(arr[:, k, 2], 97.5)),
                shortfall_per_accepted_debt=float(arr[:, k, 2].mean() / debt_all[mask].sum())))
    pd.DataFrame(policy_rows).to_csv(OUT / "policy_results.csv", index=False)

    # ---------------- outputs
    pd.DataFrame(metrics).to_csv(OUT / "metrics_by_quarter.csv", index=False)
    pd.DataFrame(diffs).to_csv(OUT / "differences.csv", index=False)
    pred = pd.concat([
        pd.DataFrame(dict(split="val", obs_id=val.id, wallet=val.user, issued_at=val.timestamp,
                          data_cutoff=val.timestamp, label_known_at=val.timestamp + H, label=yv,
                          score_B_XGB=raw_val["B_XGB"], score_B_XGB_noPCA=raw_val["B_XGB_noPCA"],
                          amount_usd=val.amountUSD.to_numpy(dtype=float),
                          score_O_XGB=base_v, p_static=p_static_v, p_quarterly_update=np.nan,
                          p_past_rate=np.nan, tier=tier_v,
                          used_for=np.where(cal, "calibration", "tier cut-offs"))),
        pd.DataFrame(dict(split="test", obs_id=test.id, wallet=test.user, issued_at=test.timestamp,
                          data_cutoff=test.timestamp, label_known_at=test.timestamp + H, label=yt,
                          score_B_XGB=raw_test["B_XGB"], score_B_XGB_noPCA=raw_test["B_XGB_noPCA"],
                          amount_usd=amount,
                          score_O_XGB=base_t, p_static=p_static_t, p_quarterly_update=p_roll,
                          p_past_rate=p_rate, tier=tier_t, used_for="evaluation")),
    ], ignore_index=True)
    pred["model_version"] = f"seed-mean of {len(seeds)} XGBoost fits; isotonic on val_calibration"
    pred["tier"] = pred.tier.map({1: "A", 2: "B", 3: "C"})
    pred.to_parquet(OUT / "predictions.parquet", index=False)
    pd.DataFrame(schedule).to_csv(OUT / "update_schedule.csv", index=False)
    meta.update(update_schedule=schedule, tier_rule=rule, tau_A=cut[0], tau_C=cut[1],
                equal_collateral_ratio=r_equal, n_priced_test=int(priced.sum()),
                policy_note="Only label-1 observations are exposed to the price shock; label-0 observations are "
                            "assumed to stay healthy. Collateral is a simulated requirement, not locked capital.",
                elapsed_minutes=round((perf_counter() - started) / 60, 1))
    (OUT / "run_meta.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")
    print(pd.DataFrame(diffs).to_string(index=False))
    print(pd.DataFrame(tier_rows).query("period == 'overall'").to_string(index=False))
    print(f"done in {meta['elapsed_minutes']} min")


if __name__ == "__main__":
    main()
