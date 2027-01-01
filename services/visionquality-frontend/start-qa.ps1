param([switch]$SkipBuild)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
Push-Location $repo
try {
    function Invoke-Docker([string[]]$Arguments) {
        & docker @Arguments
        if ($LASTEXITCODE -ne 0) { throw "Docker a retourné le code $LASTEXITCODE." }
    }

    $env:VQ360_AUTH_NETWORK = 'vq360-l11-auth'
    $env:MS02_ISSUER = 'http://127.0.0.1:8124'
    $env:MS02_RUNTIME_IMAGE = 'vq360-ms02:l15'
    $env:MS02_HOST_PORT = '8126'
    $env:MS02_MODELS_DIR = Join-Path $repo 'evidence/ms02-l09/models'
    $env:MS02_REGISTRY_SECRET_FILE = Join-Path $repo 'evidence/ms01-l11/auth-secrets/ms02-registry'
    $env:MS04_ISSUER = 'http://127.0.0.1:8124'
    $env:MS04_QUALIFICATION = 'true'
    $env:MS04_RUNTIME_IMAGE = 'vq360-ms04:l15'
    $env:MS04_HOST_PORT = '8125'
    $env:MS04_SECRETS_DIR = Join-Path $repo 'evidence/ms01-l11/auth-secrets'

    Invoke-Docker @('start', 'vq360-ms07-l11-qa-db-1', 'vq360-ms07-l11-qa-api-1', 'vq360-ms07-l11-qa-authority-1',
        'vq360-ms04-tracking-mlflow-1', 'vq360-ms01-l11-qa-data-1', 'vq360-ms01-l11-qa-inspections-1',
        'vq360-ms05-l12-qa-prefect-1', 'vq360-ms05-l12-qa-api-1', 'vq360-ms05-l12-qa-worker-1',
        'vq360-ms06-l14-qa-assistant-1', 'vq360-ms01-l11-qa-gateway-1')

    $registry = @('compose', '-p', 'vq360-ms04-l11-qa', '-f', 'services/ms04-ml-lifecycle/registry.compose.yaml',
        '-f', 'evidence/ms01-l11/registry-network.yaml')
    $vision = @('compose', '-p', 'vq360-ms02-l11-qa', '-f', 'services/ms02-computer-vision/compose.yaml',
        '-f', 'services/ms02-computer-vision/registry.compose.yaml', '-f', 'evidence/ms01-l11/vision-network.yaml')
    $portal = @('compose', '-f', 'services/visionquality-frontend/compose.yaml')
    if (-not $SkipBuild) {
        Invoke-Docker ($registry + @('build', 'api'))
        Invoke-Docker ($vision + @('build', 'api'))
        Invoke-Docker ($portal + @('build', 'frontend', 'studio'))
    }
    Invoke-Docker ($registry + @('up', '-d', '--no-build', '--wait', 'api'))
    Invoke-Docker ($vision + @('up', '-d', '--no-build', '--wait', 'api'))
    Invoke-Docker ($portal + @('up', '-d', '--no-build', '--wait', 'frontend', 'studio'))
    Invoke-Docker @('exec', 'vq360-ms01-l11-qa-gateway-1', 'nginx', '-t')
    Invoke-Docker @('exec', 'vq360-ms01-l11-qa-gateway-1', 'nginx', '-s', 'reload')
    & docker exec vq360-ms06-l14-qa-assistant-1 python -c "import http.client as h; c = h.HTTPConnection('127.0.0.1', 8000, timeout=5); c.request('GET', '/health/ready'); raise SystemExit(c.getresponse().status != 200)"
    if ($LASTEXITCODE -ne 0) {
        Write-Warning 'MS06 n''est pas pret : l''assistant sera indisponible. Verifiez qu''Ollama est demarre. Les autres modules ne dependent pas de lui.'
    }
    Write-Output 'https://127.0.0.1:8443/'
} finally {
    Pop-Location
}
