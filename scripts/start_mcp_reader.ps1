$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot

if (Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8001 is already occupied. Stop the previous MCP process first.'
}

$PreviousUser = $env:ELASTICSEARCH_USERNAME
$PreviousPassword = $env:ELASTICSEARCH_PASSWORD
$PreviousPort = $env:NEXUSOPS_MCP_PORT
$Password = Read-Host 'Password for nexusops_mcp_reader' -AsSecureString

Push-Location -LiteralPath $RepoRoot
try {
    $env:ELASTICSEARCH_USERNAME = 'nexusops_mcp_reader'
    $env:ELASTICSEARCH_PASSWORD = (
        [System.Net.NetworkCredential]::new('', $Password)
    ).Password
    $env:NEXUSOPS_MCP_PORT = '8001'

    @"
from pathlib import Path
from config import (
    ELASTICSEARCH_CA_CERTS,
    ELASTICSEARCH_VERIFY_CERTS,
    get_elasticsearch_client,
)

if not ELASTICSEARCH_VERIFY_CERTS:
    raise SystemExit("TLS verification is disabled.")
if not ELASTICSEARCH_CA_CERTS or not Path(ELASTICSEARCH_CA_CERTS).is_file():
    raise SystemExit("The Elasticsearch CA file is missing.")

with get_elasticsearch_client() as client:
    username = client.security.authenticate()["username"]
    if username != "nexusops_mcp_reader":
        raise SystemExit(f"Unexpected Elasticsearch account: {username}")
    print(f"MCP_ES_USER={username} TLS_VERIFIED=True")
"@ | python -

    if ($LASTEXITCODE -ne 0) { throw 'MCP preflight failed.' }

    python .\server.py
    if ($LASTEXITCODE -ne 0) { throw "MCP exited with code $LASTEXITCODE." }
}
finally {
    $env:ELASTICSEARCH_USERNAME = $PreviousUser
    $env:ELASTICSEARCH_PASSWORD = $PreviousPassword
    $env:NEXUSOPS_MCP_PORT = $PreviousPort
    $Password.Dispose()
    Pop-Location
}
