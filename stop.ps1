<#
VisionQuality AI 360 - stop (Windows). Stops the containers; every volume, secret and artifact is kept.
Restart later with .\start.ps1 (nothing is lost).
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
    $exe = Get-Command $candidate[0] -ErrorAction SilentlyContinue
    if (-not $exe) { continue }
    $extra = @($candidate | Select-Object -Skip 1)
    $version = & $exe.Source @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]'3.11') {
        & $exe.Source @extra (Join-Path $root 'deploy\vq360.py') stop
        exit $LASTEXITCODE
    }
}
throw 'Python 3.11 or newer was not found.'
