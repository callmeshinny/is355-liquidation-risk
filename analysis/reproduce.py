"""One command that regenerates every table, figure and the results manifest from results/raw/
(and the on-chain logs in results/logs/chain/). Works on Windows without make:

    python analysis/reproduce.py          (same as:  make results)
"""
import csv
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    print("$", " ".join(args))
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


# Metadata for each result: hypothesis, extra source data, where it appears in the paper, and a note.
# Keys are file stems; anything not listed here is still written with empty metadata.
META = {
    "Tab_T1-01_summary": ("H1", "", "Table 4", "Main comparison; LR uncertainty from 1,000 bootstrap samples"),
    "Tab_T1-02_paired": ("H1", "results/raw/T1-01_runs.csv", "Table 4; Table 6", "Paired differences over the same seeds, Holm-corrected"),
    "Tab_T1-01_shap_stability": ("exploratory", "results/raw/T1-01_shap_top15.csv", "Sect. 6.3 (3)", "Exploratory"),
    "Fig_T1-01_test_auc_by_method": ("H1", "", "Fig. 2", ""),
    "Tab_T2_ablation": ("H1", "results/raw/T2-0*_runs.csv", "Sect. 5.2", "PCA, KS threshold, calibration and calendar ablations"),
    "Fig_T2_delta_auc": ("H1", "results/raw/T2-0*_runs.csv", "Fig. 3", ""),
    "Fig_T2-04_ks_sensitivity": ("H1", "results/raw/T2-04_runs.csv", "not used (page limit)", "Same data as Fig. 3"),
    "Tab_T1-03_calibration": ("H2", "", "Table 5", "Includes constant-forecast reference bound"),
    "Tab_T1-03_paired": ("H2", "results/raw/T1-03_runs.csv", "Table 5; Table 6", ""),
    "Tab_T1-04_tiers": ("H3", "", "Table 5; Table 6", "Wilson 95% CI per tier"),
    "Tab_T1-04_cutoffs": ("H3", "", "Sect. 5.3", ""),
    "Fig_T1-04_tier_rates": ("H3", "", "not used (page limit)", "Same data as Table 5"),
    "Tab_T1-05_policy": ("H4", "", "Table 5; Table 6", "One buffer draw per seed (DEVIATIONS #11)"),
    "Fig_T1-05_policy_shocks": ("H4", "", "not used (page limit)", "Same data as Table 5"),
    "Tab_T1-06_taiwan": ("H6", "", "Sect. 5.4; Table 6", ""),
    "Tab_T7-01_quarters": ("H7", "", "Fig. 4; Table 6", ""),
    "Tab_T7-01_brier_by_quarter": ("H7", "", "Fig. 4", "Rolling recalibration is exploratory (DEVIATIONS #5)"),
    "Fig_T7-01_quarters": ("H7", "", "Fig. 4", ""),
    "Tab_T5-01_gas": ("H5", "", "Sect. 5.5; Table 6", "Anvil n=10 per function and storage state; Sepolia receipts"),
    "Fig_T5-01_gas_per_wallet": ("H5", "", "Fig. 5 (left)", ""),
    "Tab_T5-02_latency": ("descriptive", "", "Sect. 5.5", "Two windows; n per function in the table (DEVIATIONS #9)"),
    "Tab_T5-02_failures": ("descriptive", "", "Sect. 6.3 (4)", "All failures in window 1 (script v1)"),
    "Fig_T5-02_latency_ecdf": ("descriptive", "", "Fig. 5 (right)", ""),
    "Tab_T6-01_runs": ("H5", "", "Sect. 5.6", "4 Anvil runs, 1 Sepolia run (DEVIATIONS #10)"),
    "Tab_T6-02_runs": ("H5", "", "Sect. 5.6", "3 demonstration runs"),
}


def manifest():
    """results/RESULTS_MANIFEST.csv: one row per generated table and figure (R1, R2, ...)."""
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True).stdout.strip() or "unknown"
    # Results carry the commit of the code that produced them (written by experiments/run_ml.py; the
    # on-chain logs were committed with the same code). Falls back to the current HEAD.
    meta_file = ROOT / "results" / "processed" / "ml_meta.json"
    ml_commit = json.loads(meta_file.read_text()).get("git_commit", commit) if meta_file.exists() else commit
    items = sorted((ROOT / "results" / "tables").glob("Tab_*.csv")) + \
        sorted((ROOT / "results" / "figures").glob("Fig_*.pdf"))
    rows = []
    for k, path in enumerate(items, 1):
        scenario = path.stem.split("_")[1]
        source = "results/logs/chain/*.json -> experiments/chain_to_raw.py" if scenario.startswith(("T5", "T6")) \
            else f"results/raw/{scenario}*.csv"
        hyp, extra, paper, note = META.get(path.stem, ("", "", "", ""))
        rows.append(dict(result_id=f"R{k}", type="table" if path.suffix == ".csv" else "figure",
                         file=str(path.relative_to(ROOT)).replace("\\", "/"), scenario_id=scenario, hypothesis=hyp,
                         source_data=extra or source, script_command="python analysis/reproduce.py",
                         git_commit=ml_commit,
                         run_date=date.today().isoformat(), slide_no="", paper_use=paper, note=note))
    out = ROOT / "results" / "RESULTS_MANIFEST.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {out.relative_to(ROOT)} ({len(rows)} results)")


if __name__ == "__main__":
    run("experiments/chain_to_raw.py")
    run("analysis/make_project_results.py")
    manifest()
