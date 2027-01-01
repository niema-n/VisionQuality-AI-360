<#
Bring up the VisionQuality portal identity stack from nothing: generated secrets and TLS, a fresh MS07
database with its administrator and role accounts, the TLS gateway and the portal.

Only Docker is required. Nothing is reused from earlier QA stacks: every container, network and volume is
created under -Name, every secret is generated under deploy/.state/<Name>, and the principal instance
(visionquality360-authentication:dev) is never touched. The assistant (MS06) is included. The other business services (MS01 to MS05 and the Studio)
need the frozen model and dataset artifacts and are not started by this script.

  powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File services/visionquality-frontend/deploy/bootstrap.ps1
  ... -Name vq360-trial -GatewayPort 9543 -Ms07Port 9234 -Ms06Port 9236 -SubnetBase 10.231.42   # a second, independent copy
  ... -Down            # stop the stack, keep data and secrets
  ... -Down -Purge     # also delete volumes, network and generated secrets
#>
param(
    [string]$Name = 'vq360',
    [int]$GatewayPort = 9443,
    [int]$Ms07Port = 9134,
    [int]$Ms06Port = 9136,
    [string]$SubnetBase = '10.231.40',
    [string]$ImageTag = 'l15b',
    [switch]$Rebuild,
    [switch]$Down,
    [switch]$Purge
)

$ErrorActionPreference = 'Stop'
if ($Name -notmatch '^[a-z][a-z0-9-]{1,30}$') { throw '-Name must be 2 to 31 characters: lowercase letters, digits and hyphens.' }
if ($SubnetBase -notmatch '^10\.\d{1,3}\.\d{1,3}$') { throw '-SubnetBase looks like 10.231.40 (four /28 networks are carved from it).' }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$state = Join-Path $PSScriptRoot ".state/$Name"
$secrets = Join-Path $state 'secrets'
$tls = Join-Path $state 'tls'
$network = "$Name-auth"
$ms07Image = "vq360-ms07:$ImageTag"
$ms06Image = "vq360-ms06:$ImageTag"
$issuer = "http://127.0.0.1:$Ms07Port"

function Invoke-Docker([string[]]$Arguments, [string]$InputText) {
    if ($PSBoundParameters.ContainsKey('InputText')) { $InputText | & docker @Arguments } else { & docker @Arguments }
    if ($LASTEXITCODE -ne 0) { throw "docker $($Arguments[0..2] -join ' ') failed with code $LASTEXITCODE." }
}

function Test-DockerImage([string]$Image) {
    return [bool](& docker images -q $Image)
}

function New-Secret {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Save-Secret([string]$Path) {
    if (Test-Path $Path) { return (Get-Content -Raw $Path).Trim() }
    $value = New-Secret
    [IO.File]::WriteAllText($Path, $value, [Text.UTF8Encoding]::new($false))
    return $value
}

function Set-StackEnvironment {
    $env:VQ360_AUTH_NETWORK = $network
    $env:VQ_SUBNET_BASE = $SubnetBase
    $env:MS07_IMAGE = $ms07Image
    $env:MS07_SECRETS_DIR = $secrets
    $env:VQ360_SESSION_SECRETS_DIR = $secrets
    $env:MS07_ISSUER = $issuer
    $env:MS07_HOST_PORT = "$Ms07Port"
    $env:VQ_TLS_DIR = Join-Path $tls 'gateway'
    $env:VQ_GATEWAY_PORT = "$GatewayPort"
    $env:MS06_IMAGE = $ms06Image
    $env:MS06_ISSUER = $issuer
    $env:MS06_PORT = "$Ms06Port"
}

$identity = @('compose', '-p', "$Name-ms07", '-f', 'services/ms07-authentication/compose.yaml',
    '-f', 'services/visionquality-frontend/deploy/compose.ms07.yaml')
$portal = @('compose', '-p', "$Name-portal", '-f', 'services/visionquality-frontend/compose.yaml')
$assistant = @('compose', '-p', "$Name-ms06", '-f', 'services/ms06-assistant/compose.yaml',
    '-f', 'services/visionquality-frontend/deploy/compose.ms06.yaml')
$edge = @('compose', '-p', "$Name-gateway", '-f', 'services/visionquality-frontend/deploy/compose.gateway.yaml')

Push-Location $repo
try {
    Set-StackEnvironment
    if ($Down) {
        $volumes = if ($Purge) { @('-v') } else { @() }
        Invoke-Docker ($edge + @('down') + $volumes)
        Invoke-Docker ($portal + @('down', '--remove-orphans') + $volumes)
        Invoke-Docker ($assistant + @('down') + $volumes)
        Invoke-Docker ($identity + @('down') + $volumes)
        if ($Purge -and (Test-Path $state)) { Remove-Item -Recurse -Force $state }
        Write-Output "Stack '$Name' stopped$(if ($Purge) { ' and purged' })."
        return
    }

    & docker info --format '{{.ServerVersion}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Docker is not running.' }
    New-Item -ItemType Directory -Force $secrets, (Join-Path $tls 'ca'), (Join-Path $tls 'gateway') | Out-Null

    # Docker Desktop must read bind-mounted files as the current user. Keep that access on the host,
    # while allowing the intended database/service identities to read their mounted files in-container.
    $currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls.exe $state /grant:r "${currentUser}:(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' /T /C | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant the current user and Windows administrators access to stack state.' }
    & icacls.exe $state /inheritance:r /T /C | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not disable inherited access on the generated stack state.' }
    & icacls.exe $state /remove:g '*S-1-1-0' '*S-1-5-32-545' '*S-1-5-11' /T /C | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not remove broad Windows user access from generated stack state.' }

    Write-Output '1/7 Images'
    if ($Rebuild -or -not (Test-DockerImage $ms07Image)) {
        Invoke-Docker @('build', '--target', 'runtime', '-t', $ms07Image, '--build-context',
            "jwt-contract=$repo/packages/vq360-jwt-contract", 'services/ms07-authentication')
    }
    if ($Rebuild -or -not (Test-DockerImage $ms06Image)) {
        Invoke-Docker @('build', '-t', $ms06Image, '--build-context', "jwt-contract=$repo/packages/vq360-jwt-contract", 'services/ms06-assistant')
    }
    if ($Rebuild -or -not (Test-DockerImage 'vq360-frontend:l15')) { Invoke-Docker ($portal + @('build', 'frontend')) }

    Write-Output '2/7 Secrets and TLS identity'
    # Containers run as different uids (postgres 999, MS07 10001). These read-only bind mounts are
    # readable inside only the approved containers; the protected host ACL above limits local access.
    Invoke-Docker @('run', '--rm', '-u', '0', '--entrypoint', 'sh', '-v', "${secrets}:/out", $ms07Image, '-c',
        'ms07 init-secrets --directory /out && chmod 0644 /out/*')
    $tool = Join-Path $PSScriptRoot 'gen_local_tls.py'
    Invoke-Docker @('run', '--rm', '-u', '0', '--entrypoint', 'python', '-v', "${tool}:/tool.py:ro",
        '-v', "$(Join-Path $tls 'ca'):/ca", '-v', "$(Join-Path $tls 'gateway'):/out", $ms07Image, '/tool.py',
        '--ca-dir', '/ca', '--out', '/out')

    Write-Output '3/7 Authentication (MS07)'
    Invoke-Docker ($identity + @('up', '-d', '--no-build', '--wait', 'api'))

    Write-Output '4/7 Administrator and role accounts'
    $accounts = [ordered]@{ admin = 'admin'; operator = 'operator'; quality = 'quality_manager'; data = 'data_engineer';
        ml = 'ml_engineer'; viewer = 'viewer' }
    $users = foreach ($entry in @($accounts.GetEnumerator() | Where-Object { $_.Key -ne 'admin' })) {
        @{ username = "vq-$($entry.Key)"; role = $entry.Value; password = Save-Secret (Join-Path $secrets "vq-$($entry.Key)-password") }
    }
    $plan = @{ admin = @{ username = 'vq-admin'; password = Save-Secret (Join-Path $secrets 'vq-admin-password') };
        users = @($users) } | ConvertTo-Json -Depth 4 -Compress
    $script = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'provision_identity.py')))
    Invoke-Docker @('exec', '-i', "$Name-ms07-api-1", 'python', '-c',
        'import base64,sys; exec(base64.b64decode(sys.argv[1]))', $script) -InputText $plan

    Write-Output '5/7 Assistant (MS06)'
    Invoke-Docker ($assistant + @('up', '-d', '--no-build', 'assistant'))

    Write-Output '6/7 Portal'
    Invoke-Docker ($portal + @('up', '-d', '--no-build', '--wait', 'frontend'))

    Write-Output '7/7 TLS gateway'
    Invoke-Docker ($edge + @('up', '-d', '--no-build', '--wait', 'gateway'))

    Write-Output ''
    Write-Output "Portal            https://127.0.0.1:$GatewayPort/"
    Write-Output "Administrator     vq-admin   (password file: $(Join-Path $secrets 'vq-admin-password'))"
    Write-Output "Other accounts    vq-operator, vq-quality, vq-data, vq-ml, vq-viewer (vq-<name>-password in the same folder)"
    Write-Output "Browser trust     powershell.exe -File services/visionquality-frontend/deploy/trust-local-ca.ps1 -CaFile '$(Join-Path $tls 'ca/ca.pem')'"
    $health = ''
    for ($attempt = 0; $attempt -lt 20 -and $health -ne 'healthy'; $attempt++) {
        $health = (& docker inspect --format '{{.State.Health.Status}}' "$Name-ms06-assistant-1")
        if ($health -ne 'healthy') { Start-Sleep -Seconds 3 }
    }
    if ($health -ne 'healthy') { Write-Warning 'The assistant is not ready: start Ollama with the qualified model (see services/ms06-assistant).' }
    Write-Warning 'MS01 to MS05 and the Studio are not part of this script: their pages report the service as unavailable.'
} finally {
    Pop-Location
}
