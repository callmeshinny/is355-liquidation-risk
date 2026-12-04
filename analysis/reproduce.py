"""One command that regenerates every table, figure and the results manifest from results/raw/
(and the on-chain logs in results/logs/chain/). Works on Windows without make:

    python analysis/reproduce.py          (same as:  make results)
"""
import csv
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    print("$", " ".join(args))
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def manifest():
    """results/RESULTS_MANIFEST.csv: one row per generated table and figure (R1, R2, ...)."""
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True).stdout.strip() or "unknown"
    items = sorted((ROOT / "results" / "tables").glob("Tab_*.csv")) + \
        sorted((ROOT / "results" / "figures").glob("Fig_*.pdf"))
    rows = []
    for k, path in enumerate(items, 1):
        scenario = path.stem.split("_")[1]
        source = "results/logs/chain/*.json -> experiments/chain_to_raw.py" if scenario.startswith(("T5", "T6")) \
            else f"results/raw/{scenario}*.csv"
        rows.append(dict(result_id=f"R{k}", type="table" if path.suffix == ".csv" else "figure",
                         file=str(path.relative_to(ROOT)).replace("\\", "/"), scenario_id=scenario, hypothesis="",
                         source_data=source, script_command="python analysis/reproduce.py", git_commit=commit,
                         run_date=date.today().isoformat(), slide_no="", paper_use="", note=""))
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
