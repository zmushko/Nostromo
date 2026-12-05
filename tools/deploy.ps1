<#
.SYNOPSIS
  Push the working copy of software/ to the Nostromo device and restart the app.

.DESCRIPTION
  Fast iteration path: copies software/ as it is on disk (committed or not)
  over ssh, byte-compiles it on the device, restarts the running instance
  and tails the log. Device-only files (local.env, logs, history) are never
  touched.

  -Pull   Instead of copying the working tree, make the device's clone match
          origin/main: discards device-side edits to tracked files and
          untracked non-ignored files (local.env, logs, history stay), pulls,
          restarts. Use after commit + push to leave the device clean.

.EXAMPLE
  .\tools\deploy.ps1
  .\tools\deploy.ps1 -Pull
  .\tools\deploy.ps1 -Device 192.168.1.117
#>
[CmdletBinding()]
param(
    [string]$Device = "palm.local",
    [string]$User = "pi",
    [string]$RemoteRepo = "~/Nostromo",
    [switch]$Pull,
    [switch]$NoRestart
)

$ErrorActionPreference = "Stop"
$target = "$User@$Device"
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$src = Join-Path $repoRoot "software"

function Invoke-Remote([string]$cmd) {
    ssh -o BatchMode=yes -o ConnectTimeout=5 $target $cmd
    if ($LASTEXITCODE -ne 0) { throw "ssh failed ($LASTEXITCODE): $cmd" }
}

if ($Pull) {
    Write-Host "== git pull on $target"
    Invoke-Remote "cd $RemoteRepo && git checkout -q -- . && git clean -qfd -e local.env -e logs -e history && git pull -q --ff-only && git log --oneline -1"
} else {
    $tmp = Join-Path $env:TEMP ("nostromo-deploy-" + [guid]::NewGuid().ToString("N") + ".tgz")
    Write-Host "== packing $src"
    & tar -czf $tmp -C $src `
        --exclude=logs --exclude=history --exclude=__pycache__ `
        --exclude=local.env --exclude="*.pyc" --exclude="*.bak*" --exclude="*_orig*" .
    if ($LASTEXITCODE -ne 0) { throw "tar failed" }
    try {
        Write-Host "== copying to $target"
        scp -q -o BatchMode=yes $tmp "${target}:/tmp/nostromo-deploy.tgz"
        if ($LASTEXITCODE -ne 0) { throw "scp failed" }
        Invoke-Remote "cd $RemoteRepo/software && tar -xzf /tmp/nostromo-deploy.tgz && rm -f /tmp/nostromo-deploy.tgz && chmod +x start.sh && python3 -m compileall -q . && echo 'compile ok' && cd $RemoteRepo && git status --short"
    } finally {
        Remove-Item -Force $tmp -ErrorAction SilentlyContinue
    }
}

if (-not $NoRestart) {
    Write-Host "== restarting app"
    # start.sh's loop brings main.py back up within ~3 s.
    Invoke-Remote "pkill -f 'main.py --fullscree[n]' || true; sleep 8; pgrep -f 'main.py --fullscree[n]' >/dev/null && echo 'app: running' || echo 'app: NOT running'; tail -n 4 $RemoteRepo/software/logs/nostromo.log"
}
