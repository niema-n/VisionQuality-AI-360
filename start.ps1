<#
VisionQuality AI 360 - start (Windows). Needs Docker Desktop and Python 3.11+.

  .\start.ps1                       # demo profile
  .\start.ps1 -Profile full
  .\start.ps1 -AllowMissingArtifacts   # platform only when the private inference artifacts are not available
  .\start.ps1 -WithObservability    # also Prometheus, Alertmanager and Grafana (optional)
  .\start.ps1 -Doctor               # checks only

If PowerShell refuses to run the script: powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\start.ps1
#>
param(
    [ValidateSet('demo', 'full')][string]$Profile = '',
    [switch]$AllowMissingArtifacts,
    [switch]$NoBuild,
    [switch]$WithAssistant,
    [switch]$WithObservability,
    [switch]$Force,
    [switch]$Doctor
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Find-Python {
    foreach ($candidate in @(@('py', '-3'), @('python'), @('python3'))) {
        $exe = Get-Command $candidate[0] -ErrorAction SilentlyContinue
        if (-not $exe) { continue }
        $extra = @($candidate | Select-Object -Skip 1)
        $version = & $exe.Source @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]'3.11') { return @($exe.Source) + $extra }
    }
    throw 'Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and retry.'
}

$python = Find-Python
$launcher = Join-Path $root 'deploy\vq360.py'
if ($Doctor) {
    $check = @('doctor')
    if ($Profile) { $check += @('--profile', $Profile) }
    & $python[0] @($python | Select-Object -Skip 1) $launcher @check
    exit $LASTEXITCODE
}
$arguments = @('start')
if ($Profile) { $arguments += @('--profile', $Profile) }
if ($AllowMissingArtifacts) { $arguments += '--allow-missing-artifacts' }
if ($NoBuild) { $arguments += '--no-build' }
if ($WithAssistant) { $arguments += '--with-assistant' }
if ($WithObservability) { $arguments += '--with-observability' }
if ($Force) { $arguments += '--force' }
& $python[0] @($python | Select-Object -Skip 1) $launcher @arguments
exit $LASTEXITCODE
