# Weekly model drift check, started by Windows Task Scheduler. Alerts only; never changes a model.
# See docs/concepts/MODEL_DRIFT.md. Running it again in the same week does nothing.
$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $workspace 'backend'
$folder = Join-Path $workspace 'ml/experiments/model_drift'
$runLog = Join-Path $folder 'scheduler.log'
$outLog = Join-Path $folder 'latest.stdout.log'
$errLog = Join-Path $folder 'latest.stderr.log'
$attempts = 3
$retrySeconds = 1800

New-Item -ItemType Directory -Force $folder | Out-Null
$env:PYTHONUTF8 = '1'
for ($attempt = 1; $attempt -le $attempts; $attempt++) {
    $job = Start-Process -FilePath (Join-Path $backend '.venv/Scripts/python.exe') `
        -ArgumentList '-m scripts.check_model_drift' -WorkingDirectory $backend `
        -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog -Wait -PassThru
    Add-Content -LiteralPath $runLog -Encoding UTF8 -Value "$(Get-Date -Format o) exit=$($job.ExitCode)"
    Get-Content -LiteralPath $outLog, $errLog -Encoding UTF8 -Tail 12 |
        Add-Content -LiteralPath $runLog -Encoding UTF8
    if ($job.ExitCode -eq 0 -or $attempt -eq $attempts) { break }
    Start-Sleep -Seconds $retrySeconds
}
exit $job.ExitCode
