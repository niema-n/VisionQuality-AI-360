<#
Trust or untrust the local VisionQuality CA for the current Windows user.

The CA carries X.509 name constraints (localhost, 127.0.0.1, ::1) and cannot vouch
for any other host. Windows shows its own confirmation dialog on import: read the
thumbprint printed below and compare it with the dialog before accepting.
Firefox keeps a separate store and needs the same file imported in its settings.
#>
param(
    [Parameter(Mandatory, ParameterSetName = 'Trust')][string]$CaFile,
    [Parameter(Mandatory, ParameterSetName = 'Remove')][switch]$Remove
)

$ErrorActionPreference = 'Stop'
$subject = 'CN=VisionQuality local CA, O=VisionQuality AI 360 local'
if ($Remove) {
    $found = Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.Subject -eq $subject }
    $found | Remove-Item
    Write-Output "Removed $(@($found).Count) certificate(s)."
    return
}
if (-not (Test-Path $CaFile)) { throw "CA file not found: $CaFile" }
$certificate = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new((Resolve-Path $CaFile).Path)
if ($certificate.Subject -ne $subject) { throw "Unexpected certificate subject: $($certificate.Subject)" }
Write-Output "Importing $($certificate.Subject)"
Write-Output "SHA-1 thumbprint: $($certificate.Thumbprint)  expires $($certificate.NotAfter.ToString('yyyy-MM-dd'))"
Import-Certificate -FilePath $CaFile -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
Write-Output 'Trusted for the current user. Restart the browser, then open https://127.0.0.1:8443/'
