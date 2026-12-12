"""Data checks for the final version: join counts, duplicate ids, label status, wallets and liquidation events.

Run from the repository root after src/step1_load.py and src/step2_prepare.py:
    python experiments/data_audit.py
Writes results/data/data_checks.csv, results/data/data_trace_sample.csv and results/data/data_manifest.json.
Reads the raw .rds files again so that the counts do not depend on the interim files.
"""

import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from config import CONFIG  # noqa: E402
from step1_load import BORROW, read_rds  # noqa: E402

OUT = ROOT / "results" / "data"
FINAL = json.loads((ROOT / "configs" / "final.json").read_text(encoding="utf-8"))
H = CONFIG["label"]["horizon_days"] * 86400
PARTS = {"train": 4, "test": 3}
rows = []


def check(step, name, value, note=""):
    rows.append(dict(step=step, check=name, value=value, note=note))


def to_time(values):
    return pd.to_datetime(values, unit="s", utc=True) if pd.api.types.is_numeric_dtype(values) \
        else pd.to_datetime(values, utc=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    joined_all = []
    for split, n in PARTS.items():
        prefix = f"X_{split}"
        x = pd.concat([read_rds(ROOT / BORROW / prefix / f"{prefix}_{i}.rds") for i in range(1, n + 1)],
                      ignore_index=True)
        y = read_rds(ROOT / BORROW / "Account Liquidated" / f"y_{split}.rds")
        s = f"1_join_{split}"
        check(s, "feature_rows", len(x))
        check(s, "feature_rows_without_id", int(x.id.isna().sum()))
        x = x.dropna(subset=["id"])
        check(s, "feature_unique_ids", x.id.nunique())
        check(s, "feature_ids_repeated", int(x.id.duplicated(keep=False).sum()), "rows whose id occurs more than once")
        check(s, "label_rows", len(y))
        check(s, "label_unique_ids", y.id.nunique())
        check(s, "label_ids_repeated", int(y.id.duplicated(keep=False).sum()))
        j = y[["id", "timeDiff", "status"]].merge(x, on="id", how="inner")
        check(s, "joined_rows", len(j), "inner join on id; repeated ids on either side multiply rows")
        check(s, "labels_without_features", int((~y.id.isin(x.id)).sum()))
        dup = j[j.id.duplicated(keep=False)]
        check(s, "joined_rows_with_repeated_id", len(dup))
        check(s, "repeated_ids", dup.id.nunique())
        if len(dup):
            cols = [c for c in dup.columns if c != "id"]
            identical = dup.groupby("id")[cols].nunique(dropna=False).le(1).all(axis=1)
            check(s, "repeated_ids_all_columns_identical", int(identical.sum()),
                  "these could be kept once; the pipeline drops all of them")
            check(s, "repeated_ids_with_conflicting_values", int((~identical).sum()),
                  "different content under one id; dropped, never resolved by keeping the first row")
            differing = dup.groupby("id")[cols].nunique(dropna=False).gt(1).sum().sort_values(ascending=False)
            check(s, "columns_that_differ_most", ";".join(differing[differing > 0].head(5).index), "")
        j["source_split"] = split
        joined_all.append(j)

    frame = pd.concat(joined_all, ignore_index=True)
    unique = frame.loc[~frame.id.duplicated(keep=False)].copy()
    check("2_dedup", "rows_after_dropping_repeated_ids", len(unique))
    unique["time"] = to_time(unique.timestamp)
    positive = unique.status.eq(1) & unique.timeDiff.le(H)
    negative = unique.timeDiff.gt(H)
    unknown = ~(positive | negative)
    check("3_label", "label_1_liquidated_within_horizon", int(positive.sum()))
    check("3_label", "label_0_followed_full_horizon", int(negative.sum()))
    check("3_label", "label_unknown_excluded", int(unknown.sum()),
          "censored before 17.43 days without liquidation; excluded, never set to 0")
    lab = unique.loc[~unknown].assign(label=positive[~unknown].astype(int))

    # windows of the final version
    w = CONFIG["split_d5"]["windows"]
    test_start = pd.Timestamp(FINAL["test_start"], tz="UTC")
    val_end = test_start - pd.Timedelta(seconds=H)
    bounds = {"train_core": (None, w["train_core"][1]), "inner_val": tuple(w["inner_val"]),
              "val_calibration": (w["val"][0], FINAL["calibration_tier_split"]),
              "val_tiers": (FINAL["calibration_tier_split"], val_end), "test": (test_start, None)}
    assigned = pd.Series(False, index=lab.index)
    for name, (a, b) in bounds.items():
        m = lab.time.notna()
        if a is not None:
            m &= lab.time.ge(pd.Timestamp(a, tz="UTC") if isinstance(a, str) else a)
        if b is not None:
            m &= lab.time.lt(pd.Timestamp(b, tz="UTC") if isinstance(b, str) else b)
        assigned |= m
        sub = lab[m]
        check("4_split", f"{name}_rows", len(sub), f"{sub.time.min()} to {sub.time.max()}" if len(sub) else "")
        check("4_split", f"{name}_wallets", sub.user.nunique())
        check("4_split", f"{name}_label_1", int(sub.label.sum()))
        if name == "val_tiers":
            latest_label = (sub.time + pd.to_timedelta(sub.timeDiff.clip(upper=H), unit="s")).max()
            check("4_split", "val_latest_label_time", str(latest_label),
                  f"must be before the test start {test_start}")
    check("4_split", "rows_in_gaps_between_windows", int((~assigned).sum()), "purged, not used")

    # wallets and liquidation events
    check("5_wallet", "wallets", lab.user.nunique())
    per = lab.groupby("user").size()
    check("5_wallet", "observations_per_wallet_median", float(per.median()))
    check("5_wallet", "observations_per_wallet_p99", float(per.quantile(0.99)))
    check("5_wallet", "wallets_with_one_observation", int(per.eq(1).sum()))
    pos = lab[lab.label.eq(1)].copy()
    pos["event_time"] = (pd.to_numeric(pos.time.astype("int64") // 10**9) + pos.timeDiff).round()
    events = pos.groupby(["user", "event_time"]).size()
    check("5_wallet", "label_1_observations", len(pos))
    check("5_wallet", "distinct_liquidation_events_approx", len(events),
          "label-1 borrows of one wallet with the same liquidation time are counted as one event")
    check("5_wallet", "label_1_observations_per_event_max", int(events.max()) if len(events) else 0)

    # 20 varied wallets traced by hand (debugging sample, not for inference)
    stats = lab.groupby("user").agg(n=("id", "size"), liquidated=("label", "max"), first=("time", "min"))
    rng = np.random.default_rng(11)
    picks = []
    for mask in (stats.n.ge(10) & stats.liquidated.eq(1), stats.n.ge(10) & stats.liquidated.eq(0),
                 stats.n.eq(1) & stats.liquidated.eq(1), stats.n.eq(1) & stats.liquidated.eq(0)):
        cand = stats.index[mask]
        picks += list(rng.choice(cand, size=min(4, len(cand)), replace=False))
    near = lab.loc[(lab.time - test_start).abs().lt(pd.Timedelta(days=20)), "user"].unique()
    picks += list(rng.choice(near, size=min(4, len(near)), replace=False))
    trace = lab[lab.user.isin(picks)].sort_values(["user", "time"])
    trace = trace[["user", "id", "time", "timeDiff", "status", "label", "source_split"]
                  + [c for c in ("amountUSD", "reserve") if c in trace]]
    trace["user"] = trace.user.map(lambda u: hashlib.sha256(str(u).encode()).hexdigest()[:12])
    trace.to_csv(OUT / "data_trace_sample.csv", index=False)

    # feature inventory: group, reference time and drift statistic of every model input
    sys.path.insert(0, str(ROOT / "experiments"))
    from run_ml import CALENDAR, load_fin  # noqa: E402
    _, all_cols, ks = load_fin()
    inv = []
    for c in all_cols:
        if c in CALENDAR or c.startswith("isWeekend"):
            group = "calendar of the borrow time"
        elif c.startswith("user"):
            group = "wallet history up to and including this borrow"
        elif "_" in c:
            group = "one-hot encoded category of this borrow"
        elif c in ("amount", "amountUSD", "amountETH", "logAmountUSD") or c.lower().startswith("amount"):
            group = "this borrow event"
        else:
            group = "market or reserve state at the borrow time"
        inv.append(dict(feature=c, group=group, prefix=re.match(r"[a-z]+", c).group(0) if re.match(r"[a-z]+", c) else c,
                        ks_statistic=ks.get(c), kept_by_ks_015=ks.get(c, 0.0) < CONFIG["features"]["ks_threshold"],
                        reference_time="timestamp of the Borrow event (inclusive)",
                        source="FinSurvival Borrow feature files (X_train_*.rds, X_test_*.rds)"))
    inv = pd.DataFrame(inv)
    inv.to_csv(OUT / "feature_inventory.csv", index=False)
    check("6_features", "model_features", len(inv))
    check("6_features", "features_kept_by_ks_filter", int(inv.kept_by_ks_015.sum()))
    for g, n in inv.group.value_counts().items():
        check("6_features", f"group: {g}", int(n))

    hashes = ROOT / "results" / "logs" / "data_sha256.csv"
    raw_files = sorted((ROOT / BORROW).rglob("*.rds"))
    downloaded = min(os.path.getmtime(f) for f in raw_files) if raw_files else None
    manifest = dict(
        dataset="FinSurvival (Borrow to Account Liquidated task)",
        source="Zenodo record 17352978, DOI 10.5281/zenodo.17352978, Data.zip (about 699 MB)",
        dataset_version="v1 (Zenodo record 17352978)",
        download_date_from_file_times=datetime.fromtimestamp(downloaded, timezone.utc).date().isoformat()
        if downloaded else None,
        benchmark_code_used="no; only the data files are used, with this repository's own pipeline",
        license="CC BY 4.0",
        code_repository="https://github.com/Large-Transaction-Models/DMLR_DeFi_Survival_Benchmark",
        files_sha256=str(hashes.relative_to(ROOT)) if hashes.exists() else None,
        local_path=str(BORROW),
        time_range=[str(lab.time.min()), str(lab.time.max())],
        observation_unit="one row = one Borrow event of an account with its features; one wallet can have many rows",
        label=f"1 if Account Liquidated within {CONFIG['label']['horizon_days']} days of the Borrow, "
              "0 if followed for the full horizon without liquidation, otherwise unknown and excluded",
        score_time="the score uses the features of the Borrow event itself, so it is a post-origination "
                   "monitoring score; it is not a pre-loan approval score",
        audit_date=date.today().isoformat(),
        audit_run_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    (OUT / "data_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    pd.DataFrame(rows).to_csv(OUT / "data_checks.csv", index=False)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
