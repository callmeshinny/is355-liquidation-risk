"""Write the SHA-256 of every input data file to results/logs/data_sha256.csv (data is not in the repo)."""
import csv
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
rows = []
for path in sorted((ROOT / "data" / "raw").rglob("*")):
    if path.is_file():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append(dict(file=str(path.relative_to(ROOT)).replace("\\", "/"), bytes=path.stat().st_size, sha256=digest))
out = ROOT / "results" / "logs" / "data_sha256.csv"
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=["file", "bytes", "sha256"])
    writer.writeheader()
    writer.writerows(rows)
print(f"{len(rows)} files hashed -> {out.relative_to(ROOT)}")
