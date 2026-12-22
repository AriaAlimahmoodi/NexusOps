param(
    [string]$Revision = 'HEAD'
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$base = 'nexusops-app:task12-count-explanation'
$baseId = 'sha256:3e51fd6e85c2332332c9d8eeda877bc525ee313b9ed86fed877ff0b8cced48df'
$app = 'tools/persian_ui/app.py'
$sha = git -C $repo rev-parse --verify "$Revision^{commit}"
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the release commit.' }
$actual = docker image inspect $base --format '{{.Id}}'
if ($LASTEXITCODE -ne 0 -or $actual -ne $baseId) { throw "Required local base image: $baseId" }

$context = Join-Path ([IO.Path]::GetTempPath()) ("nexusops-ui-" + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path (Join-Path $context 'tools/persian_ui')
$container = $null
try {
    $patch = Join-Path $context 'file-binding.patch'
    git -C $repo diff --output=$patch "$sha^" $sha -- $app
    if ($LASTEXITCODE -ne 0 -or (Get-Item $patch).Length -eq 0) { throw 'Missing file binding diff.' }
    $container = docker create $base
    if ($LASTEXITCODE -ne 0) { throw 'Could not open the base image.' }
    docker cp "${container}:/app/$app" (Join-Path $context $app)
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract the base handler.' }
    git -C $context apply --whitespace=nowarn $patch
    if ($LASTEXITCODE -ne 0) { throw 'Could not apply the release commit to the base handler.' }
    Remove-Item -LiteralPath $patch

    @"
FROM $base
LABEL org.opencontainers.image.revision="$sha"
COPY $app /app/$app
RUN python -c "from pathlib import Path; p = Path('/app/$app'); compile(p.read_bytes(), str(p), 'exec')"
"@ | Set-Content -Encoding Ascii (Join-Path $context 'Dockerfile')
    $tag = "nexusops-app:v1-ui-$($sha.Substring(0,12))"
    docker build --pull=false --tag $tag $context
    if ($LASTEXITCODE -ne 0) { throw 'UI build failed.' }
    docker image inspect $tag --format '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
    if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the built image.' }
} finally {
    if ($container) { docker rm $container | Out-Null }
    if ($context.StartsWith([IO.Path]::GetTempPath(), [StringComparison]::OrdinalIgnoreCase) -and
        (Split-Path $context -Leaf) -match '^nexusops-ui-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $context -Recurse -Force
    }
}
