# Weekly job started by Windows Task Scheduler: update the 4H network's simulated ledger, then check
# model drift. Simulation and alerts only; never changes a model. Both steps are safe to run again.
# See docs/concepts/PATTERN_NET_FORWARD.md and docs/concepts/MODEL_DRIFT.md.
$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $workspace 'backend'
$folder = Join-Path $workspace 'ml/experiments/model_drift'
$runLog = Join-Path $folder 'scheduler.log'
$attempts = 3
$retrySeconds = 1800
# The ledger goes first so the drift report sees the latest trades. It needs PyTorch (ml/.venv).
$steps = @(
    @{ Name = 'ledger'; Python = 'ml/.venv/Scripts/python.exe'; Arguments = '-m scripts.forward_pattern_net update' },
    @{ Name = 'drift'; Python = 'backend/.venv/Scripts/python.exe'; Arguments = '-m scripts.check_model_drift' }
)

function Invoke-Step($step) {
    $outLog = Join-Path $folder "latest-$($step.Name).stdout.log"
    $errLog = Join-Path $folder "latest-$($step.Name).stderr.log"
    $job = Start-Process -FilePath (Join-Path $workspace $step.Python) -ArgumentList $step.Arguments `
        -WorkingDirectory $backend -WindowStyle Hidden -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog -Wait -PassThru
    Add-Content -LiteralPath $runLog -Encoding UTF8 `
        -Value "$(Get-Date -Format o) $($step.Name) exit=$($job.ExitCode)"
    Get-Content -LiteralPath $outLog, $errLog -Encoding UTF8 -Tail 12 |
        Add-Content -LiteralPath $runLog -Encoding UTF8
    return $job.ExitCode -eq 0
}

New-Item -ItemType Directory -Force $folder | Out-Null
$env:PYTHONUTF8 = '1'
# One failing step does not stop the other; only failed steps are retried.
for ($attempt = 1; $attempt -le $attempts; $attempt++) {
    $steps = @($steps | Where-Object { -not (Invoke-Step $_) })
    if ($steps.Count -eq 0) { exit 0 }
    if ($attempt -lt $attempts) { Start-Sleep -Seconds $retrySeconds }
}
exit 1
