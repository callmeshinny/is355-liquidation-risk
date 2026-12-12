"""Figures and summary tables of the final version, built only from results/final/ and results/data/.

    python analysis/make_final_results.py
Writes results/final/figures/Fig_F*.pdf/.png and results/final/tables/Tab_F*.csv.
"""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from paper_style import COLORS, GREY, LINES, MARKERS, save, setup  # noqa: E402

F = ROOT / "results" / "final"
FIG, TAB = F / "figures", F / "tables"
NAMES = {"B_XGB": "XGB + PCA", "B_XGB_noPCA": "XGB, no PCA", "O_XGB": "XGB, no PCA + KS",
         "static": "Fitted once", "quarterly_update": "Quarterly update", "past_rate": "Past rate",
         "tiered_allocation": "Tiered", "uniform_equal_collateral": "Uniform, equal collateral",
         "shuffled_tiers": "Shuffled tiers (equal collateral)"}


def short(q):
    return q.replace("20", "", 1)


def main():
    TAB.mkdir(parents=True, exist_ok=True)
    m = pd.read_csv(F / "metrics_by_quarter.csv")
    quarters = sorted(p for p in m.period.unique() if p[:2] == "20")

    # Fig F1: RQ1 ROC-AUC and RQ2 Brier per quarter
    fig, (a, b) = setup("double", height_ratio=0.30, ncols=2)
    for i, meth in enumerate(("B_XGB", "B_XGB_noPCA", "O_XGB")):
        v = m[(m.rq == "RQ1") & (m.method == meth) & (m.metric == "roc_auc")].set_index("period").value
        a.plot([short(q) for q in quarters], v[quarters], color=COLORS[i], marker=MARKERS[i],
               linestyle=LINES[i], label=NAMES[meth])
    a.set_ylabel("Test ROC-AUC")
    a.legend(loc="lower right")
    for i, meth in enumerate(("static", "quarterly_update", "past_rate")):
        v = m[(m.rq == "RQ2") & (m.method == meth) & (m.metric == "brier")].set_index("period").value
        b.plot([short(q) for q in quarters], v[quarters], color=COLORS[i], marker=MARKERS[i],
               linestyle=LINES[i], label=NAMES[meth])
    b.set_ylabel("Brier score")
    b.legend(loc="upper left")
    for ax in (a, b):
        ax.tick_params(axis="x", rotation=45)
    save(fig, "Fig_F1_quarters", FIG)

    # Fig F2: RQ3 shortfall and threshold hits at equal collateral
    p = pd.read_csv(F / "policy_results.csv")
    fig, (a, b) = setup("double", height_ratio=0.30, ncols=2)
    for i, pol in enumerate(("tiered_allocation", "uniform_equal_collateral", "shuffled_tiers")):
        s = p[p.policy == pol].sort_values("shock")
        x = (-s.shock * 100).astype(int)
        a.plot(x, s.shortfall_usd_mean / 1e6, color=COLORS[i], marker=MARKERS[i], linestyle=LINES[i],
               label=NAMES[pol])
        a.fill_between(x, s.shortfall_usd_p2_5 / 1e6, s.shortfall_usd_p97_5 / 1e6, color=COLORS[i], alpha=0.15,
                       linewidth=0)
        b.plot(x, s.hit_threshold_mean, color=COLORS[i], marker=MARKERS[i], linestyle=LINES[i], label=NAMES[pol])
    a.set_xlabel("Collateral price drop (%)")
    a.set_ylabel("Simulated shortfall (M USD)")
    b.set_xlabel("Collateral price drop (%)")
    b.set_ylabel("Loans below maintenance")
    a.legend(loc="upper left")
    save(fig, "Fig_F2_policy", FIG)

    # Fig F3: RQ2 reliability (left) and RQ3 collateral-shortfall trade-off at a 30% drop (right)
    pred = pd.read_parquet(F / "predictions.parquet")
    test = pred[pred.split == "test"]
    edges = [0, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 1.0]
    fig, (a, b) = setup("double", height_ratio=0.32, ncols=2)
    rel = []
    for i, meth in enumerate(("static", "quarterly_update", "past_rate")):
        col = f"p_{meth}"
        bins = pd.cut(test[col], edges, include_lowest=True)
        g = test.groupby(bins, observed=True).agg(predicted=(col, "mean"), observed=("label", "mean"),
                                                   n=("label", "size"), label_1=("label", "sum"))
        g = g[g.n >= 100]
        rel.append(g.assign(method=meth))
        a.plot(g.predicted.clip(lower=1e-3), g.observed, color=COLORS[i], marker=MARKERS[i], linestyle=LINES[i],
               label=NAMES[meth])          # a bin with mean prediction below 0.1% is drawn at 0.1%
    lim = [0.001, 0.5]
    a.set_xlim(8e-4, 0.7)
    a.set_ylim(5e-4, 0.5)
    a.plot(lim, lim, color=GREY, linewidth=0.8, linestyle=":")
    a.set_xscale("log")
    a.set_yscale("log")
    a.set_xlabel("Mean predicted probability")
    a.set_ylabel("Observed liquidation rate")
    a.legend(loc="upper left")
    pd.concat(rel).to_csv(TAB / "Tab_F9_reliability.csv")
    s30 = p[p.shock == -0.3]
    sweep = s30[s30.policy.str.startswith("uniform_sweep_")].sort_values("required_collateral_usd")
    b.plot(sweep.required_collateral_usd / 1e9, sweep.shortfall_usd_mean / 1e6, color=GREY, marker=".",
           label="Uniform ratio 1.15 to 1.60")
    for i, pol in enumerate(("tiered_allocation", "shuffled_tiers")):
        r = s30[s30.policy == pol].iloc[0]
        b.errorbar(r.required_collateral_usd / 1e9, r.shortfall_usd_mean / 1e6,
                   yerr=[[(r.shortfall_usd_mean - r.shortfall_usd_p2_5) / 1e6],
                         [(r.shortfall_usd_p97_5 - r.shortfall_usd_mean) / 1e6]],
                   color=COLORS[[0, 2][i]], marker=MARKERS[[0, 2][i]], capsize=3, linestyle="none", label=NAMES[pol])
    b.set_xlabel("Required collateral (bn USD)")
    b.set_ylabel("Shortfall at a 30% drop (M USD)")
    b.legend(loc="upper right")
    save(fig, "Fig_F3_reliability_tradeoff", FIG)

    # summary tables (CSV; the paper typesets them)
    seeds = pd.read_csv(F / "rq1_seed_runs.csv")
    t1 = seeds.groupby("method").agg(n_seeds=("seed", "size"), n_features=("n_features", "first"),
                                     auc_mean=("test_auc", "mean"), auc_sd=("test_auc", "std"),
                                     pr_mean=("test_pr_auc", "mean"), pr_sd=("test_pr_auc", "std"))
    ens = m[(m.rq == "RQ1") & (m.period == "overall") & m.metric.isin(["roc_auc", "pr_auc"])]
    t1 = t1.join(ens.pivot_table(index="method", columns="metric", values="value").add_prefix("seed_mean_score_"))
    t1.to_csv(TAB / "Tab_F1_rq1.csv")
    rq2 = m[(m.rq == "RQ2") & m.period.isin(["overall", "mean_of_quarters"]) & m.metric.isin(["brier", "log_loss"])]
    rq2.pivot_table(index="method", columns=["metric", "period"], values="value").to_csv(TAB / "Tab_F2_rq2.csv")
    pd.read_csv(F / "differences.csv").to_csv(TAB / "Tab_F3_differences.csv", index=False)
    pd.read_csv(F / "tiers.csv").query("period == 'overall'").to_csv(TAB / "Tab_F4_tiers.csv", index=False)
    p.to_csv(TAB / "Tab_F5_policy.csv", index=False)
    tr = json.loads((F / "contract_traces.json").read_text())["steps"]
    pd.DataFrame(tr).to_csv(TAB / "Tab_F6_contract_traces.csv", index=False)
    g = pd.read_csv(F / "contract_gas_v1_v2.csv")
    g.pivot_table(index=["scenario", "step", "function"], columns="version", values="gas_used") \
        .to_csv(TAB / "Tab_F7_gas_v1_v2.csv")
    # where the debt sits by tier (explains the RQ3 shortfall), test observations with a positive amount
    t = pred[(pred.split == "test") & (pred.amount_usd > 0)]
    top = t.amount_usd >= t.amount_usd.quantile(0.99)
    debt = pd.DataFrame({
        "observations": t.groupby("tier").size(),
        "debt_share": t.groupby("tier").amount_usd.sum() / t.amount_usd.sum(),
        "share_of_top1pct_borrows": t[top].tier.value_counts(normalize=True),
        "share_of_liquidated_debt": t[t.label == 1].groupby("tier").amount_usd.sum() / t[t.label == 1].amount_usd.sum(),
    }).fillna(0)
    debt.to_csv(TAB / "Tab_F8_debt_by_tier.csv")
    print(debt.round(3))
    print("tables:", sorted(x.name for x in TAB.glob("*.csv")))


if __name__ == "__main__":
    main()
