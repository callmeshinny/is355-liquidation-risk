"""Figures and tables of the revised report (after the Week 6 review).

    python analysis/make_revision_figures.py
Reads results/final/*.csv, predictions.parquet and results/final/revision/*.csv (from
analysis/revision_experiments.py). Writes results/final/figures/Fig_R*.pdf/.png and Fig_A1 (repository only),
and results/final/tables/Tab_R*.csv.
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from paper_style import COLORS, GREY, LINES, MARKERS, save, setup  # noqa: E402

F = ROOT / "results" / "final"
R = F / "revision"
FIG, TAB = F / "figures", F / "tables"
LNCS = 4.8  # text width of an LNCS page in inches: figures keep their font size
NAMES = {"B_XGB": "XGB + PCA", "B_XGB_noPCA": "XGB, no PCA", "O_XGB": "XGB, no PCA + KS",
         "static": "Fitted once", "quarterly_update": "Quarterly update", "past_rate": "Past rate",
         "tiered": "Tiered", "uniform_r_star": "Uniform $r^*$", "shuffled": "Shuffled tiers"}


def short(q):
    return q.replace("20", "", 1)


def main():
    TAB.mkdir(parents=True, exist_ok=True)
    m = pd.read_csv(F / "metrics_by_quarter.csv")
    quarters = sorted(p for p in m.period.unique() if p[:2] == "20")

    # Fig R1: Brier score per quarter (RQ1 of the revised report)
    fig, ax = setup(LNCS, height_ratio=0.30)
    for i, meth in enumerate(("static", "quarterly_update", "past_rate")):
        v = m[(m.rq == "RQ2") & (m.method == meth) & (m.metric == "brier")].set_index("period").value
        ax.plot([short(q) for q in quarters], v[quarters], color=COLORS[i], marker=MARKERS[i],
                linestyle=LINES[i], label=NAMES[meth])
    n1 = m[(m.rq == "RQ1") & (m.method == "data") & (m.metric == "n_label_1")].set_index("period").value
    ax.set_xticks(range(len(quarters)))
    ax.set_xticklabels([f"{short(q)}\n({int(n1[q])})" for q in quarters])
    ax.set_ylabel("Brier score")
    ax.legend(loc="upper left", ncol=3)
    save(fig, "Fig_R1_brier_quarters", FIG)

    # Fig R2: label-conditioned and portfolio-wide shocks, and the collateral-shortfall trade-off
    pr = pd.read_csv(R / "policy_revision.csv")
    base = pr[(pr.scenario == "per_observation") & (pr.buffer_max == 0.2)]
    fig, axes = setup(LNCS * 1.15, height_ratio=0.34, ncols=3)
    for ax, scope, unit, div in ((axes[0], "label_1", "M USD", 1e6), (axes[1], "portfolio", "bn USD", 1e9)):
        for i, pol in enumerate(("tiered", "uniform_r_star", "shuffled")):
            s = base[(base.shock_scope == scope) & (base.policy == pol)].sort_values("shock")
            x = (-s.shock * 100).astype(int)
            ax.plot(x, s.shortfall_usd_mean / div, color=COLORS[i], marker=MARKERS[i], linestyle=LINES[i],
                    label=NAMES[pol])
            ax.fill_between(x, s.shortfall_usd_p2_5 / div, s.shortfall_usd_p97_5 / div, color=COLORS[i],
                            alpha=0.15, linewidth=0)
        ax.set_xlabel("Price drop (%)")
        ax.set_ylabel(f"Shortfall ({unit})")
    axes[0].set_title("(a) later-liquidated borrows", fontsize=7)
    axes[1].set_title("(b) every accepted borrow", fontsize=7)
    axes[0].legend(loc="upper left")
    p = pd.read_csv(F / "policy_results.csv")
    s30 = p[p.shock == -0.3]
    sweep = s30[s30.policy.str.startswith("uniform_sweep_")].sort_values("required_collateral_usd")
    c = axes[2]
    c.plot(sweep.required_collateral_usd / 1e9, sweep.shortfall_usd_mean / 1e6, color=GREY, marker=".",
           label="Uniform 1.15-1.60")
    for i, pol in ((0, "tiered_allocation"), (2, "shuffled_tiers")):
        r = s30[s30.policy == pol].iloc[0]
        c.errorbar(r.required_collateral_usd / 1e9, r.shortfall_usd_mean / 1e6,
                   yerr=[[(r.shortfall_usd_mean - r.shortfall_usd_p2_5) / 1e6],
                         [(r.shortfall_usd_p97_5 - r.shortfall_usd_mean) / 1e6]],
                   color=COLORS[i], marker=MARKERS[i], capsize=2, linestyle="none",
                   label="Tiered" if i == 0 else "Shuffled")
    c.set_xlabel("Required collateral (bn USD)")
    c.set_ylabel("Shortfall at -30% (M USD)")
    c.set_title("(c) trade-off, case (a)", fontsize=7)
    c.set_xlim(right=float(sweep.required_collateral_usd.max() / 1e9) + 12)
    c.legend(loc="upper right", fontsize=6, handlelength=1.2, borderaxespad=0.1)
    fig.subplots_adjust(wspace=0.45)
    save(fig, "Fig_R2_policy", FIG)

    # Fig A1 (repository only): ROC-AUC per quarter and reliability
    pred = pd.read_parquet(F / "predictions.parquet")
    test = pred[pred.split == "test"]
    fig, (a, b) = setup("double", height_ratio=0.32, ncols=2)
    for i, meth in enumerate(("B_XGB", "B_XGB_noPCA", "O_XGB")):
        v = m[(m.rq == "RQ1") & (m.method == meth) & (m.metric == "roc_auc")].set_index("period").value
        a.plot([short(q) for q in quarters], v[quarters], color=COLORS[i], marker=MARKERS[i],
               linestyle=LINES[i], label=NAMES[meth])
    a.set_ylabel("Test ROC-AUC")
    a.legend(loc="lower right")
    a.tick_params(axis="x", rotation=45)
    edges = [0, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 1.0]
    for i, meth in enumerate(("static", "quarterly_update", "past_rate")):
        col = f"p_{meth}"
        g = test.groupby(pd.cut(test[col], edges, include_lowest=True), observed=True) \
            .agg(predicted=(col, "mean"), observed=("label", "mean"), n=("label", "size"))
        g = g[g.n >= 100]
        b.plot(g.predicted.clip(lower=1e-3), g.observed, color=COLORS[i], marker=MARKERS[i], linestyle=LINES[i],
               label=NAMES[meth])
    b.plot([1e-3, 0.5], [1e-3, 0.5], color=GREY, linewidth=0.8, linestyle=":")
    b.set_xscale("log")
    b.set_yscale("log")
    b.set_xlim(8e-4, 0.7)
    b.set_ylim(5e-4, 0.5)
    b.set_xlabel("Mean predicted probability")
    b.set_ylabel("Observed liquidation rate")
    b.legend(loc="upper left")
    save(fig, "Fig_A1_auc_reliability", FIG)

    # tables for the paper (CSV; typeset by hand)
    pd.read_csv(R / "brier_decomposition.csv").to_csv(TAB / "Tab_R1_brier_decomposition.csv", index=False)
    pd.read_csv(R / "protocol_ablation.csv").to_csv(TAB / "Tab_R2_protocol_ablation.csv", index=False)
    pr[pr.shock == -0.3].to_csv(TAB / "Tab_R3_policy_minus30.csv", index=False)
    pd.read_csv(R / "tiers_timing.csv").to_csv(TAB / "Tab_R4_tiers_timing.csv", index=False)
    pd.read_csv(R / "base_sensitivity.csv").to_csv(TAB / "Tab_R5_base_sensitivity.csv", index=False)
    inv = R / "invariant_search.csv"
    if inv.exists():
        d = pd.read_csv(inv)
        d.groupby(["contract", "design"]).agg(found=("found", "sum"), runs=("found", "size"),
                                              median_sequences=("sequences", "median"),
                                              min_sequences=("sequences", "min"),
                                              max_sequences=("sequences", "max")) \
            .to_csv(TAB / "Tab_R6_invariant_search.csv")
    print("tables:", sorted(x.name for x in TAB.glob("Tab_R*.csv")))


if __name__ == "__main__":
    main()
