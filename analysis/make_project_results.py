"""Build every table (results/tables, CSV + LaTeX) and figure (results/figures, PDF + PNG) of the
Week 5 report from results/raw/. Run from the repository root:  python analysis/make_project_results.py
(or  make results). Missing raw files are skipped with a message.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from aggregate import ci95, holm
from paper_style import COLORS, GREY, LINES, MARKERS, save, setup

ROOT = Path(__file__).resolve().parents[1]
RAW, TAB = ROOT / "results" / "raw", ROOT / "results" / "tables"
PAPER_AUC = {"B_LR": 0.723, "B_XGB": 0.732}          # FinSurvival borrow->liquidated, as registered in Week 4
BACS_TAIWAN_AUC = 0.71                                # read from BACS Fig. 6 (SVM), approximate
METHOD_ORDER = ["B_LR", "O_LR", "B_XGB", "B_XGB_noPCA", "O_XGB"]
LABEL = {"B_LR": "LR (baseline)", "O_LR": "LR (ours)", "B_XGB": "XGB+PCA (baseline)",
         "B_XGB_noPCA": "XGB all feat.", "O_XGB": "XGB (ours)", "O_XGB_PCA": "ours + PCA",
         "O_XGB_ks010": "KS 0.10", "O_XGB_ks020": "KS 0.20", "O_XGB_ks030": "KS 0.30",
         "O_XGB_nocal": "ours - calendar"}


def read(stem):
    path = RAW / f"{stem}.csv"
    if not path.exists():
        print(f"skip: results/raw/{stem}.csv not found")
        return None
    df = pd.read_csv(path)
    return df[df.get("status", "ok").fillna("ok").eq("ok")] if "status" in df else df


def write(df, stem, caption, fmt="%.4g"):
    TAB.mkdir(parents=True, exist_ok=True)
    df.to_csv(TAB / f"{stem}.csv", index=False)
    (TAB / f"{stem}.tex").write_text(df.to_latex(index=False, float_format=fmt, caption=caption,
                                                 label=f"tab:{stem}", na_rep="--", escape=True), encoding="utf-8")
    print(f"table  {stem}")


def summary(values):
    v = np.asarray(values, dtype=float)
    m, lo, hi = ci95(v)
    return dict(n=len(v), mean=m, sd=v.std(ddof=1) if len(v) > 1 else np.nan, ci95_low=lo, ci95_high=hi)


def paired(df, method, baseline, metric, key="seed"):
    a = df[(df.method == method) & (df.metric == metric)][[key, "value"]]
    b = df[(df.method == baseline) & (df.metric == metric)][[key, "value"]]
    j = a.merge(b, on=key, suffixes=("", "_b"))
    d = (j.value - j.value_b).to_numpy()
    if len(d) < 2:
        return None
    m, lo, hi = ci95(d)
    p_t = stats.ttest_1samp(d, 0).pvalue
    try:
        p_w = stats.wilcoxon(d).pvalue
    except ValueError:
        p_w = np.nan
    return dict(method=method, baseline=baseline, metric=metric, n_pairs=len(d), mean_diff=m,
                sd_diff=d.std(ddof=1), ci95_low=lo, ci95_high=hi, p_ttest=p_t, p_wilcoxon=p_w,
                wins=int((d > 0).sum()), losses=int((d < 0).sum()))


def wilson(pos, n, z=1.959963984540054):
    if n == 0:
        return np.nan, np.nan
    p = pos / n
    den = 1 + z**2 / n
    c = (p + z**2 / (2 * n)) / den
    r = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / den
    return max(0, c - r), min(1, c + r)


# ------------------------------------------------------------------ T1-01 / T1-02 / T2
def t1_main():
    df = read("T1-01_runs")
    if df is None:
        return
    rows = []
    for m in [x for x in METHOD_ORDER if x in set(df.method)]:
        s = summary(df[(df.method == m) & (df.metric == "test_roc_auc")].value)
        pr = df[(df.method == m) & (df.metric == "test_pr_auc")].value
        gap = df[(df.method == m) & (df.metric == "val_test_gap")].value
        if s["n"] == 1:                       # LR: one deterministic fit, CI from the test bootstrap
            boot = df[df.method == m].set_index("metric").value
            s["sd"] = boot.get("test_roc_auc_bootstrap_sd", np.nan)
            s["ci95_low"] = boot.get("test_roc_auc_bootstrap_ci_low", np.nan)
            s["ci95_high"] = boot.get("test_roc_auc_bootstrap_ci_high", np.nan)
        rows.append(dict(method=LABEL[m], n=s["n"], test_auc_mean=s["mean"], test_auc_sd=s["sd"],
                         ci95_low=s["ci95_low"], ci95_high=s["ci95_high"], paper_auc=PAPER_AUC.get(m),
                         diff_vs_paper=s["mean"] - PAPER_AUC[m] if m in PAPER_AUC else None,
                         test_pr_auc_mean=pr.mean(), val_test_gap_mean=gap.mean()))
    write(pd.DataFrame(rows), "Tab_T1-01_summary",
          "T1-01: test ROC-AUC (mean, SD, 95\\% CI over seeds), PR-AUC and validation-to-test gap")
    tests = [paired(df, "O_XGB", "B_XGB_noPCA", "test_roc_auc"), paired(df, "O_XGB", "B_XGB_noPCA", "val_test_gap"),
             paired(df, "O_XGB", "B_XGB", "test_roc_auc"), paired(df, "O_XGB", "B_XGB", "test_pr_auc"),
             paired(df, "B_XGB_noPCA", "B_XGB", "test_roc_auc")]
    out = pd.DataFrame([t for t in tests if t])
    out["p_holm"] = holm(out.p_ttest)
    out["noninferior_margin_0.02"] = out.ci95_low > -0.02
    write(out, "Tab_T1-02_paired", "T1-02: paired differences over matched seeds (95\\% t CI, Holm-adjusted p)")

    # figure: per-seed dots + mean and 95% CI
    fig, ax = setup("single")
    methods = [m for m in METHOD_ORDER if m in set(df.method)]
    rng = np.random.default_rng(0)
    for i, m in enumerate(methods):
        v = df[(df.method == m) & (df.metric == "test_roc_auc")].value.to_numpy()
        ax.scatter(i + rng.uniform(-0.1, 0.1, len(v)), v, s=9, alpha=0.6, color=COLORS[i % 6],
                   marker=MARKERS[i % 6], linewidths=0)
        if len(v) > 1:
            m_, lo, hi = ci95(v)
            ax.errorbar(i + 0.25, m_, yerr=[[m_ - lo], [hi - m_]], fmt=MARKERS[i % 6], color=COLORS[i % 6],
                        capsize=2, markersize=4)
        if m in PAPER_AUC:
            ax.scatter(i + 0.25, PAPER_AUC[m], marker="x", color="black", s=18, zorder=5)
    ax.set_xticks(range(len(methods)), [LABEL[m].replace(" (", "\n(") for m in methods], fontsize=6)
    ax.set_ylabel("Test ROC-AUC")
    ax.text(0.99, 0.02, "dots: seeds; bar: mean ± 95% CI; x: paper", transform=ax.transAxes, ha="right",
            va="bottom", fontsize=6, color=GREY)
    save(fig, "Fig_T1-01_test_auc_by_method")


def t2_ablation():
    base = read("T1-01_runs")
    parts = [base] + [read(s) for s in ("T2-02_runs", "T2-04_runs", "T2-06_runs")]
    parts = [p for p in parts if p is not None]
    if base is None or len(parts) < 2:
        return
    df = pd.concat(parts)
    rows = []
    for scen, m in (("T2-01", "B_XGB_noPCA"), ("T2-02", "O_XGB_PCA"), ("T2-04", "O_XGB_ks010"),
                    ("T2-04", "O_XGB_ks020"), ("T2-04", "O_XGB_ks030"), ("T2-06", "O_XGB_nocal")):
        for metric in ("test_roc_auc", "val_test_gap"):
            r = paired(df, m, "O_XGB", metric)
            if r:
                nfeat = df[(df.method == m) & (df.metric == "n_features")].value
                rows.append(dict(scenario=scen, variant=LABEL[m], metric=metric, n_features=nfeat.mean(),
                                 **{k: r[k] for k in ("n_pairs", "mean_diff", "sd_diff", "ci95_low", "ci95_high",
                                                      "p_ttest", "wins", "losses")}))
    out = pd.DataFrame(rows)
    out["p_holm"] = holm(out.p_ttest)
    write(out, "Tab_T2_ablation", "T2: each variant minus the full method O\\_XGB on matched seeds (95\\% t CI)")
    auc = out[out.metric == "test_roc_auc"].reset_index(drop=True)
    fig, ax = setup("single")
    y = np.arange(len(auc))
    ax.errorbar(auc.mean_diff, y, xerr=[auc.mean_diff - auc.ci95_low, auc.ci95_high - auc.mean_diff],
                fmt="o", color=COLORS[0], capsize=2, markersize=4)
    ax.axvline(0, color=GREY, lw=0.8)
    ax.set_yticks(y, [f"{s}: {v}" for s, v in zip(auc.scenario, auc.variant)], fontsize=6)
    ax.set_xlabel("Δ test ROC-AUC vs. ours (mean ± 95% CI, n=5 seeds)")
    save(fig, "Fig_T2_delta_auc")

    ks = df[df.method.isin(["O_XGB_ks010", "O_XGB", "O_XGB_ks020", "O_XGB_ks030"]) & (df.metric == "test_roc_auc")]
    ks = ks[ks.seed.isin(df[df.method == "O_XGB_ks010"].seed)]
    thr = {"O_XGB_ks010": 0.10, "O_XGB": 0.15, "O_XGB_ks020": 0.20, "O_XGB_ks030": 0.30}
    g = ks.assign(t=ks.method.map(thr)).groupby("t").value
    stats_ = pd.DataFrame({t: summary(v) for t, v in g}).T
    fig, ax = setup("single")
    ax.plot(stats_.index, stats_["mean"], marker="o", color=COLORS[1])
    ax.fill_between(stats_.index, stats_.ci95_low, stats_.ci95_high, color=COLORS[1], alpha=0.2, linewidth=0)
    ax.set_xlabel("KS drop threshold D (registered: 0.15)")
    ax.set_ylabel("Test ROC-AUC (mean, 95% CI band)")
    save(fig, "Fig_T2-04_ks_sensitivity")


# ------------------------------------------------------------------ T1-03 calibration
def t1_calibration():
    df = read("T1-03_runs")
    if df is None:
        return
    rows = []
    for m in ("raw", "isotonic", "platt", "constant_val_prevalence"):
        for metric in ("test_brier", "test_ece", "test_mean_prediction"):
            s = summary(df[(df.method == m) & (df.metric == metric)].value)
            rows.append(dict(method=m, metric=metric, **s))
    prev = df[df.metric == "test_prevalence"].value.mean()
    rows.append(dict(method="observed", metric="test_prevalence", n=len(df[df.metric == "test_prevalence"]),
                     mean=prev))
    write(pd.DataFrame(rows), "Tab_T1-03_calibration", "T1-03: test Brier, ECE and mean prediction (5 seeds)")
    tests = [paired(df, "isotonic", "raw", "test_brier"), paired(df, "platt", "raw", "test_brier"),
             paired(df, "isotonic", "constant_val_prevalence", "test_brier"),
             paired(df, "isotonic", "raw", "test_ece")]
    out = pd.DataFrame([t for t in tests if t])
    out["p_holm"] = holm(out.p_ttest)
    write(out, "Tab_T1-03_paired", "T1-03: paired Brier/ECE differences (negative = better)")


# ------------------------------------------------------------------ T1-04 tiers
def t1_tiers():
    df = read("T1-04_runs")
    if df is None:
        return
    rows = []
    for rule in ("fixed", "percentile"):
        d = df[df.method == rule]
        for name in "ABC":
            n = d[d.metric == f"loan_n_{name}"].value.sum()
            pos = d[d.metric == f"loan_pos_{name}"].value.sum()
            lo, hi = wilson(pos, n)
            share = d[d.metric == f"loan_share_{name}"].value
            rate = d[d.metric == f"loan_rate_{name}"].value.dropna()
            wshare = d[d.metric == f"wallet_share_{name}"].value
            rows.append(dict(rule=rule, tier=name, seeds=len(share), loan_share_mean=share.mean(),
                             loan_share_sd=share.std(ddof=1), liq_rate_mean=rate.mean() if len(rate) else np.nan,
                             liq_rate_sd=rate.std(ddof=1) if len(rate) > 1 else np.nan,
                             pooled_rate=pos / n if n else np.nan, pooled_wilson_low=lo, pooled_wilson_high=hi,
                             wallet_share_mean=wshare.mean()))
    out = pd.DataFrame(rows)
    taus = df[df.metric.isin(["tau_A", "tau_C"])].groupby(["method", "metric"]).value.agg(["mean", "min", "max"])
    write(out, "Tab_T1-04_tiers", "T1-04: tier share and test liquidation rate by rule (5 seeds; pooled Wilson 95\\% CI)")
    write(taus.reset_index(), "Tab_T1-04_cutoffs", "T1-04: cut-offs chosen on validation (range over seeds)")
    fig, ax = setup("single")
    for i, rule in enumerate(("fixed", "percentile")):
        d = out[out.rule == rule]
        x = np.arange(3) + (i - 0.5) * 0.25
        ax.errorbar(x, d.pooled_rate * 100, yerr=[(d.pooled_rate - d.pooled_wilson_low) * 100,
                                                    (d.pooled_wilson_high - d.pooled_rate) * 100],
                    fmt=MARKERS[i], color=COLORS[i], capsize=2, markersize=4, linestyle="none", label=rule)
    ax.set_xticks(range(3), ["A", "B", "C"])
    ax.set_yscale("log")
    ax.set_ylabel("Test liquidation rate (%, log)")
    ax.set_xlabel("Tier")
    ax.legend()
    save(fig, "Fig_T1-04_tier_rates")


# ------------------------------------------------------------------ T1-05 policy
def t1_policy():
    df = read("T1-05_runs")
    if df is None:
        return
    rows = []
    for (m, metric), g in df.groupby(["method", "metric"], sort=False):
        rows.append(dict(policy=m, metric=metric, **summary(g.value)))
    write(pd.DataFrame(rows), "Tab_T1-05_policy", "T1-05: lending policies on test loans (5 seeds)")
    shocks = [-10, -20, -30, -40]
    fig, axes = setup("double", height_ratio=0.32, ncols=2)
    for i, pol in enumerate(["uniform", "tiered", "tiered_alt"]):
        d = df[df.method == pol]
        if d.empty:
            continue
        for ax, kind in zip(axes, ("liquidated_share", "bad_debt_share")):
            means = [d[d.metric == f"{kind}_{s}pct"].value.mean() * 100 for s in shocks]
            ax.plot(shocks, means, marker=MARKERS[i], color=COLORS[i], linestyle=LINES[i],
                    label=pol.replace("_alt", " (alt., exploratory)"))
    axes[0].set_ylabel("Liquidated loans (% of accepted)")
    axes[1].set_ylabel("Bad debt (% of accepted debt)")
    for ax in axes:
        ax.set_xlabel("Collateral price shock (%)")
    axes[0].legend()
    save(fig, "Fig_T1-05_policy_shocks")


# ------------------------------------------------------------------ T1-06 Taiwan
def t1_taiwan():
    df = read("T1-06_runs")
    if df is None:
        return
    rows = [dict(method=m, metric=metric, **summary(g.value)) for (m, metric), g in df.groupby(["method", "metric"])]
    out = pd.DataFrame(rows)
    out["bacs_reported_auc"] = np.where(out.metric == "test_roc_auc", BACS_TAIWAN_AUC, np.nan)
    write(out, "Tab_T1-06_taiwan", "T1-06: Taiwan UCI 350 test metrics (5 seeds; BACS value read from its Fig. 6)")


# ------------------------------------------------------------------ T7-01 quarters
def t7_quarters():
    df = read("T7-01_quarters")
    if df is None:
        return
    rows = []
    for (q, m, metric), g in df.groupby(["period", "method", "metric"]):
        rows.append(dict(quarter=q, method=m, metric=metric, **summary(g.value)))
    out = pd.DataFrame(rows)
    write(out, "Tab_T7-01_quarters", "T7-01: metrics per test quarter (5 seeds)")
    piv = out[out.metric == "brier"].pivot(index="quarter", columns="method", values="mean")
    write(piv.reset_index(), "Tab_T7-01_brier_by_quarter", "T7-01: mean test Brier per quarter (5 seeds)")
    fig, axes = setup("double", height_ratio=0.32, ncols=2)
    qs = sorted(out.quarter.unique())
    x = np.arange(len(qs))
    prev = out[(out.metric == "prevalence")].set_index("quarter").reindex(qs)
    axes[0].plot(x, prev["mean"] * 100, marker="o", color=GREY, label="observed")
    for i, m in enumerate(["static_isotonic", "rolling_isotonic"]):
        d = out[(out.metric == "mean_prediction") & (out.method == m)].set_index("quarter").reindex(qs)
        axes[0].plot(x, d["mean"] * 100, marker=MARKERS[i + 1], color=COLORS[i + 1], linestyle=LINES[i + 1],
                     label=m.replace("_", " "))
    axes[0].set_ylabel("Liquidation rate / mean P (%)")
    for i, m in enumerate(["constant_val_prevalence", "static_isotonic", "rolling_isotonic"]):
        d = out[(out.metric == "brier") & (out.method == m)].set_index("quarter").reindex(qs)
        axes[1].plot(x, d["mean"], marker=MARKERS[i], color=COLORS[i], linestyle=LINES[i], label=m.replace("_", " "))
        axes[1].fill_between(x, d.ci95_low, d.ci95_high, color=COLORS[i], alpha=0.15, linewidth=0)
    axes[1].set_ylabel("Brier score (mean, 95% CI band)")
    for ax in axes:
        ax.set_xticks(x, qs, rotation=45, fontsize=6)
        ax.legend(fontsize=6)
    save(fig, "Fig_T7-01_quarters")


def shap_stability():
    path = RAW / "T1-01_shap_top15.csv"
    if not path.exists():
        return
    df = pd.read_csv(path)
    top = df[df["rank"] <= 10]
    seeds = df.seed.nunique()
    out = (top.groupby("feature").agg(seeds_in_top10=("seed", "nunique"), mean_rank=("rank", "mean"),
                                      mean_abs_shap=("mean_abs_shap", "mean"), calendar=("calendar", "first"))
           .sort_values(["seeds_in_top10", "mean_rank"], ascending=[False, True]).reset_index())
    out["seeds_total"] = seeds
    write(out, "Tab_T1-01_shap_stability", "Top-10 SHAP features of O\\_XGB: frequency across seeds and mean rank")


# ------------------------------------------------------------------ T5 gas and latency
def t5_gas():
    parts = [read(s) for s in ("T5-01_gas_anvil", "T5-01_gas_sepolia")]
    parts = [p for p in parts if p is not None]
    if not parts:
        return
    df = pd.concat(parts)
    df["network"] = df.network.str.split(" ").str[0]
    g = (df.groupby(["network", "contract", "function", "input_size", "state"], dropna=False)
         .agg(n=("gas_used", "size"), mean=("gas_used", "mean"), min=("gas_used", "min"), max=("gas_used", "max"),
              estimated=("estimated_gas", "first")).reset_index())
    g["diff_vs_estimate_pct"] = 100 * (g["mean"] / g["estimated"] - 1)
    g["gas_per_item"] = g["mean"] / g.input_size
    g["cost_eth_at_20gwei"] = g["mean"] * 20e-9
    write(g, "Tab_T5-01_gas", "T5-01: gas per call by network, function, input size and storage state")
    fig, ax = setup("single")
    k = 0
    for (net, state), d in g[g.function == "set_scores_batch"].groupby(["network", "state"]):
        d = d.sort_values("input_size")
        ax.plot(d.input_size, d.gas_per_item, marker=MARKERS[k], color=COLORS[k], linestyle=LINES[k],
                label=f"{net}, {state}")
        k += 1
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Wallets per set_scores_batch call")
    ax.set_ylabel("Gas per wallet")
    ax.legend()
    save(fig, "Fig_T5-01_gas_per_wallet")


def t5_latency():
    df_all = pd.read_csv(RAW / "T5-02_latency.csv") if (RAW / "T5-02_latency.csv").exists() else None
    if df_all is None:
        print("skip: T5-02")
        return
    rows = []
    for (fn, w), g in df_all.groupby(["function", "window"]):
        ok = g[g.ok]
        rows.append(dict(function=fn, window=w, n_ok=len(ok), n_failed=int((~g.ok).sum()),
                         median_s=ok.latency_s.median(), p95_s=ok.latency_s.quantile(0.95),
                         max_s=ok.latency_s.max(), median_gas=ok.gas_used.median()))
    for fn, g in df_all.groupby("function"):
        ok = g[g.ok]
        rows.append(dict(function=fn, window="all", n_ok=len(ok), n_failed=int((~g.ok).sum()),
                         median_s=ok.latency_s.median(), p95_s=ok.latency_s.quantile(0.95), max_s=ok.latency_s.max(),
                         median_gas=ok.gas_used.median()))
    write(pd.DataFrame(rows), "Tab_T5-02_latency",
          "T5-02: Sepolia latency to receipt + 1 confirmation (s) per function and window; failed calls counted")
    fail = df_all[~df_all.ok][["window", "cycle", "function", "error", "script_version"]]
    write(fail, "Tab_T5-02_failures", "T5-02: failed Sepolia calls and their causes")
    fig, ax = setup("single")
    for i, (fn, d) in enumerate(df_all[df_all.ok].groupby("function", sort=False)):
        x = np.sort(d.latency_s.to_numpy())
        ax.step(x, np.arange(1, len(x) + 1) / len(x), where="post", color=COLORS[i % 6], linestyle=LINES[i % 6],
                label=f"{fn} (n={len(x)})")
    ax.axhline(0.95, color=GREY, linewidth=0.6, linestyle=":")
    ax.axvline(12, color=GREY, linewidth=0.6, linestyle="--")
    ax.text(12.3, 0.05, "1 block", fontsize=6, color=GREY)
    ax.set_xlabel("Latency to receipt + 1 confirmation on Sepolia (s)")
    ax.set_ylabel("Fraction of transactions")
    ax.legend(loc="lower right", fontsize=6)
    save(fig, "Fig_T5-02_latency_ecdf")


def t6():
    for stem, caption in (("T6-01_runs", "T6-01: off-chain export vs on-chain state per fresh run"),
                          ("T6-02_runs", "T6-02: liquidation receipt vs balances per demo run")):
        df = read(stem)
        if df is None:
            continue
        idx = "method" if "method" in df else "run"
        cols = ["run", idx] if idx != "run" else ["run"]
        write(df.pivot_table(index=cols, columns="metric", values="value").reset_index(), f"Tab_{stem}", caption)


def main():
    for step in (t1_main, t2_ablation, t1_calibration, t1_tiers, t1_policy, t1_taiwan, t7_quarters,
                 shap_stability, t5_gas, t5_latency, t6):
        try:
            step()
        except Exception as error:          # one broken table must not hide the others
            print(f"ERROR in {step.__name__}: {error}")
            raise


if __name__ == "__main__":
    main()
