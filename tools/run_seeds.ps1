# Run Steps 3-5 for several seeds with the frozen M2 configuration and time each seed.
# Usage (repo root, .venv active):  .\tools\run_seeds.ps1            -> all 7 H1 seeds
#                                    .\tools\run_seeds.ps1 -Seeds 11  -> one seed (timing check)
# Steps 1-2 must have been run once. Results per seed go to results/runs/seed_<s>/.
param([int[]]$Seeds = @(11, 22, 33, 44, 55, 66, 77))
$ErrorActionPreference = "Stop"

function Run($what) {
    python @what
    if ($LASTEXITCODE -ne 0) { throw "Failed: python $($what -join ' ')" }
}

$out = "results/runs"
New-Item -ItemType Directory -Force $out | Out-Null
if (Test-Path results/pilot_model.json) { Remove-Item results/pilot_model.json }  # start a clean model log
$total = [Diagnostics.Stopwatch]::StartNew()

foreach ($s in $Seeds) {
    $t = [Diagnostics.Stopwatch]::StartNew()
    $models = @("B_XGB", "B_XGB_noPCA", "O_XGB")
    if ($s -eq 11) { $models = @("B_LR", "O_LR") + $models }   # LR is deterministic: run once
    foreach ($m in $models) { Run @("src/step3_train.py", "--model", $m, "--seed", "$s") }
    Run @("src/step4_calibrate.py", "--seed", "$s")
    Run @("src/step5_tiers.py", "--seed", "$s")
    $dir = "$out/seed_$s"
    New-Item -ItemType Directory -Force $dir | Out-Null
    Copy-Item results/pilot_calib.json, results/pilot_tiers.json, results/pilot_reliability.csv $dir
    Write-Host ("Seed {0} done in {1:N0} s" -f $s, $t.Elapsed.TotalSeconds) -ForegroundColor Green
}

Copy-Item results/pilot_model.json "$out/models_all_seeds.json"
pip freeze | Out-File -Encoding utf8 "$out/requirements.txt"
python --version | Out-File -Encoding utf8 "$out/python_version.txt"
Write-Host ("All seeds done in {0:N1} min" -f $total.Elapsed.TotalMinutes) -ForegroundColor Green
Write-Host "Week 4 pilot files in results/ were overwritten: run  git restore results/  to bring them back."
