[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory=$true)][string]$ComposeRoot,
    [Parameter(Mandatory=$true)][string]$SnapshotDirectory
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path -LiteralPath $ComposeRoot).ProviderPath
$Base = Join-Path $Root 'compose.elasticsearch-ha.yaml'
$Bootstrap = Join-Path $Root 'compose.elasticsearch-ha.bootstrap.yaml'
$Source = 'nexusops-local-elasticsearch-1'
$Nodes = @('nexusops-es01','nexusops-es02','nexusops-es03')
$RecoveryPassword = Join-Path $env:LOCALAPPDATA 'NexusOps\es-ha-recovery-v1\secret\password'
$env:NEXUSOPS_HA_TLS_DIR = (Join-Path $env:LOCALAPPDATA 'NexusOps\es-ha-tls-v1').Replace('\','/')
$env:NEXUSOPS_HA_REALM_DIR = (Join-Path $env:LOCALAPPDATA 'NexusOps\es-ha-recovery-v1\realm').Replace('\','/')
$env:NEXUSOPS_HA_SNAPSHOT_DIR = (Resolve-Path -LiteralPath $SnapshotDirectory).ProviderPath.Replace('\','/')
$Required = @($Base,$Bootstrap,$RecoveryPassword,"$env:NEXUSOPS_HA_REALM_DIR/users",
    "$env:NEXUSOPS_HA_REALM_DIR/users_roles","$env:NEXUSOPS_HA_TLS_DIR/trust/ca.crt",
    "$env:NEXUSOPS_HA_SNAPSHOT_DIR/index.latest")
foreach ($Node in $Nodes) {
    $Required += @("$env:NEXUSOPS_HA_TLS_DIR/nodes/$Node/$Node.crt",
        "$env:NEXUSOPS_HA_TLS_DIR/nodes/$Node/$Node.key")
}
foreach ($Path in $Required) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Required file missing: $Path" }
}
$Password = [IO.File]::ReadAllText($RecoveryPassword).Trim()
if ($Password -cnotmatch '^[A-F0-9]{64}$') { throw 'Unexpected recovery password format.' }

function Docker {
    $Output = & docker.exe @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed: $($args[0])" }
    $Output
}

function Inspect([string]$Name) {
    @((Docker container inspect $Name | Out-String) | ConvertFrom-Json)[0]
}

function EnvValue($Container, [string]$Key) {
    $Prefix = $Key + '='
    $Entry = @($Container.Config.Env | Where-Object { $_.StartsWith($Prefix) })
    if ($Entry.Count -ne 1 -or $Entry[0].Length -le $Prefix.Length) {
        throw "Required setting unavailable: $Key on $($Container.Name)"
    }
    $Entry[0].Substring($Prefix.Length)
}

$Old = Inspect $Source
if ($Old.State.Health.Status -ne 'healthy' -or
    $Old.Config.Labels.'com.docker.compose.project' -ne 'nexusops-local' -or
    $Old.Config.Labels.'com.docker.compose.service' -ne 'elasticsearch') {
    throw 'The original Elasticsearch container was not found healthy.'
}
$OldId = $Old.Id
$OldVolume = @($Old.Mounts | Where-Object Destination -eq '/usr/share/elasticsearch/data')[0].Name
if (-not $OldVolume) { throw 'Original data volume was not found.' }

$Ui = Inspect 'nexusops-local-ui-1'
$Mcp = Inspect 'nexusops-local-mcp-1'
$N8n = Inspect 'nexusops-local-n8n-1'
$env:NEXUSOPS_ES_ADMIN_PASSWORD = EnvValue $Old 'ELASTIC_PASSWORD'
$env:NEXUSOPS_ES_UI_PASSWORD = EnvValue $Ui 'ELASTICSEARCH_PASSWORD'
$env:NEXUSOPS_ES_MCP_PASSWORD = EnvValue $Mcp 'ELASTICSEARCH_PASSWORD'
$env:N8N_ENCRYPTION_KEY = EnvValue $N8n 'N8N_ENCRYPTION_KEY'

$Tag = [DateTime]::UtcNow.ToString('yyyyMMddHHmmss')
$Project = "nexusops-ha-$Tag"
$Network = "$Project-backend"
$CaVolume = "$Project-client-ca"
$RunDir = Join-Path $env:LOCALAPPDATA "NexusOps\ha-cutover-$Tag"
$Plans = @()
foreach ($C in @($Ui,$Mcp)) {
    $Labels = $C.Config.Labels
    $Service = $Labels.'com.docker.compose.service'
    if ($Labels.'com.docker.compose.project' -ne 'nexusops-local' -or
        $Service -notin @('ui','mcp') -or $C.State.Health.Status -ne 'healthy') {
        throw "Unexpected or unhealthy app container: $($C.Name)"
    }
    if ($Service -eq 'ui' -and ($C.Config.Cmd -join ' ') -notmatch '--workers\s+1$') {
        throw 'UI must retain its single-worker configuration.'
    }
    $ArgsList = @('compose','--project-directory',$Labels.'com.docker.compose.project.working_dir',
        '-p','nexusops-local')
    foreach ($File in ($Labels.'com.docker.compose.project.config_files' -split ',')) {
        if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { throw "Missing Compose file: $File" }
        $ArgsList += @('-f',$File)
    }
    Docker @ArgsList config --quiet
    $Plans += @{ Service=$Service; Image=$C.Image; User=$C.Config.User; Name=$C.Name.TrimStart('/'); Id=$C.Id; Args=$ArgsList;
        Override=(Join-Path $RunDir "compose.$Service.ha.yaml") }
}

if (-not $PSCmdlet.ShouldProcess('NexusOps daily Elasticsearch service', 'Snapshot, migrate, verify failover, commit live cutover or roll back')) {
    return
}

New-Item -ItemType Directory -Path $RunDir | Out-Null
$NetworkOverride = Join-Path $RunDir 'compose.ha.network.yaml'
@"
networks:
  es-ha:
    name: $Network
"@ | Set-Content -LiteralPath $NetworkOverride -Encoding ascii
$HA = @('compose','-p',$Project,'-f',$Base,'-f',$NetworkOverride)
$FirstStart = $HA + @('-f',$Bootstrap)
Docker @FirstStart config --quiet
$null = Docker volume create $CaVolume
$PublicCa = [Convert]::ToBase64String([IO.File]::ReadAllBytes("$env:NEXUSOPS_HA_TLS_DIR/trust/ca.crt"))
$InstallCa = "set -eu; chmod 755 /trust; printf %s $PublicCa | base64 -d > /trust/ca.crt; chmod 644 /trust/ca.crt"
$InstallCa | & docker.exe run --rm -i --network none --user 0 --entrypoint bash --mount "type=volume,source=$CaVolume,target=/trust" $Old.Image -c 'tr -d ''\015'' | bash'
if ($LASTEXITCODE -ne 0) { throw 'Public CA volume preparation failed.' }
foreach ($P in $Plans) {
    $Service = $P.Service
    $Override = @"
services:
  ${Service}:
    environment:
      ELASTICSEARCH_URL: https://nexusops-es01:9200
      ELASTICSEARCH_HOSTS: https://nexusops-es01:9200,https://nexusops-es02:9200,https://nexusops-es03:9200
      ELASTICSEARCH_VERIFY_CERTS: "true"
      ELASTICSEARCH_CA_CERTS: /run/es-ca/ca.crt
    networks:
      default: {}
      ha-es-client: {}
    volumes:
      - type: volume
        source: ha-client-ca
        target: /run/es-ca
        read_only: true
networks:
  ha-es-client:
    external: true
    name: $Network
volumes:
  ha-client-ca:
    external: true
    name: $CaVolume
"@
    [IO.File]::WriteAllText($P.Override, $Override, [Text.UTF8Encoding]::new($false))
    $A = $P.Args
    Docker @A -f $P.Override config --quiet
    $RunUser = @()
    if ($P.User) { $RunUser = @('--user',$P.User) }
    Docker run --rm --network none @RunUser --entrypoint sh --mount "type=volume,source=$CaVolume,target=/run/es-ca,readonly" $P.Image -c 'test -s /run/es-ca/ca.crt && test -r /run/es-ca/ca.crt'
    Write-Host "PASS: public CA readable by $Service image user"
}
Write-Host "Cutover records: $RunDir"

function Es-Request {
    param([string]$Container,[string]$Path,[string]$Method='GET',
        [hashtable]$Body,[switch]$Original)
    if ($Path -notmatch '^[A-Za-z0-9_.,?&=/:*-]*$' -or $Method -notin @('GET','PUT','POST')) {
        throw 'Unexpected API request path or method.'
    }
    $Ca = if ($Original) { 'config/ca/ca.crt' } else { 'config/ha-ca/ca.crt' }
    $Auth = if ($Original) { 'elastic:${ELASTIC_PASSWORD:?}' } else { "nexusops_migration_recovery:$Password" }
    $Command = 'set -eu' + "`n" +
        ('curl -fsS --max-time 180 --cacert {0} --user "{1}" -X {2} "https://localhost:9200/{3}"' -f $Ca,$Auth,$Method,$Path)
    if ($null -ne $Body) {
        $Json = $Body | ConvertTo-Json -Compress -Depth 10
        $Command += " -H 'Content-Type: application/json' --data-binary '$Json'"
    }
    $Result = $Command | & docker.exe exec -i $Container bash -c 'tr -d ''\015'' | bash'
    if ($LASTEXITCODE -ne 0) { throw "Elasticsearch request failed: $Method $Path on $Container" }
    $Parsed = ($Result | Out-String) | ConvertFrom-Json
    if ($Parsed -is [array]) { foreach ($Item in $Parsed) { $Item } } else { $Parsed }
}

function Ha-Container([string]$Node) {
    $Ids = @(Docker @HA ps -q $Node)
    if ($Ids.Count -ne 1) { throw "Expected one running destination container for $Node." }
    $Ids[0]
}

function Wait-HA([string]$Node,[int]$Count,[string]$Status,[string]$IndexScope = '') {
    $HealthPath = '_cluster/health'
    if ($IndexScope) { $HealthPath += '/' + $IndexScope }
    $Deadline = [DateTime]::UtcNow.AddSeconds(150)
    do {
        try {
            $H = Es-Request (Ha-Container $Node) "${HealthPath}?wait_for_nodes=$Count&wait_for_status=$Status&timeout=5s&expand_wildcards=open,hidden"
            if (-not $H.timed_out -and $H.number_of_nodes -eq $Count -and
                $H.unassigned_primary_shards -eq 0) { return $H }
        } catch { }
        Start-Sleep -Seconds 3
    } while ([DateTime]::UtcNow -lt $Deadline)
    throw "Destination did not reach $Status with $Count nodes."
}

function Get-AliasRows([string]$Container,[switch]$Original) {
    $Rows = Es-Request $Container '_cat/aliases?format=json&h=alias,index,is_write_index' -Original:$Original
    $Lines = foreach ($Row in $Rows) {
        if (-not $Row.alias -or -not $Row.index) { throw 'Malformed alias row.' }
        if ($Row.alias -notlike '.*') { "$($Row.alias)|$($Row.index)|$($Row.is_write_index)" }
    }
    $Lines | Sort-Object
}

function Get-IndexRows([string]$Container,[switch]$Original) {
    $Rows = Es-Request $Container '_cat/indices?format=json&h=index,docs.count,pri,rep' -Original:$Original
    $Lines = foreach ($Row in $Rows) {
        if (-not $Row.index) { throw 'Malformed index row.' }
        if ($Row.index -notlike '.*') { "$($Row.index)|$($Row.'docs.count')|$($Row.pri)|$($Row.rep)" }
    }
    $Lines | Sort-Object
}

function Assert-SameRows([string[]]$Before,[string[]]$After,[string]$Label) {
    if (-not $Before.Count -or -not $After.Count) { throw "$Label returned an empty inventory." }
    $Diff = @(Compare-Object -ReferenceObject $Before -DifferenceObject $After -CaseSensitive)
    if ($Diff.Count) {
        $Diff | Format-Table SideIndicator,InputObject -AutoSize | Out-Host
        throw "$Label mismatch. In the diff, <= is before and => is after."
    }
}

$Expected = [ordered]@{
    curriculum_catalog_national_real = 336
    curriculum_program_rules_national_real = 2
    course_skill_evidence_real = 854
    job_postings_synthetic_iran_ce = 100000
    student_outcomes_synthetic_iran_ce = 136055
}
$AppAccess = @{}
function Test-AppReads([string]$Phase) {
    foreach ($P in $Plans) {
        $Import = if ($P.Service -eq 'ui') {
            'from config import get_serving_elasticsearch_client as factory'
        } else {
            'from tools.runtime.config import get_elasticsearch_client as factory'
        }
        $Probe = $Import + "`n" + @'
import json
import sys
from os import environ
from elasticsearch import AuthorizationException

expect = {
    "curriculum_catalog_national_real": 336,
    "curriculum_program_rules_national_real": 2,
    "course_skill_evidence_real": 854,
    "job_postings_synthetic_iran_ce": 100000,
    "student_outcomes_synthetic_iran_ce": 136055,
}
phase, service = sys.argv[1:]
if phase != "source":
    assert environ["ELASTICSEARCH_HOSTS"].split(",") == [
        "https://nexusops-es01:9200", "https://nexusops-es02:9200", "https://nexusops-es03:9200"
    ]
access = {}
with factory() as es:
    for alias, count in expect.items():
        try:
            result = es.count(index=alias)
        except AuthorizationException as exc:
            if service != "mcp" or exc.status_code != 403:
                raise
            access[alias] = "403"
        else:
            assert not result["_shards"]["failed"] and result["count"] == count, (alias, result)
            access[alias] = "read"
assert "read" in access.values(), access
print(json.dumps(access, sort_keys=True))
'@
        $Result = $Probe | & docker.exe exec -i $P.Name python - $Phase $P.Service
        if ($LASTEXITCODE -ne 0) { throw "$Phase client test failed: $($P.Service)" }
        $Report = ($Result -join '') | ConvertFrom-Json
        $Rows = @($Report.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value)" })
        if ($Phase -eq 'source') {
            $AppAccess[$P.Service] = $Rows
            $Rows | Set-Content -LiteralPath (Join-Path $RunDir "source-$($P.Service)-access.txt") -Encoding ascii
        } else {
            Assert-SameRows $AppAccess[$P.Service] $Rows "$Phase $($P.Service) alias access"
        }
        Write-Host "PASS: $Phase $($P.Service) access ($($Rows -join ', '))"
    }
}

function Test-UiChat([string]$Phase) {
    $Probe = @'
import json
from urllib.request import Request, urlopen

checks = [
    (
      "\u0633\u0631\u0641\u0635\u0644 \u062f\u0631\u0633 CSE-112 \u0686\u06cc\u0633\u062a\u061f",
      "curriculum_catalog_national_real", "CSE-112",
    ),
    (
      "\u062f\u0631 \u062f\u0627\u062f\u0647\u200c\u0647\u0627\u06cc \u0628\u0627\u0632\u0627\u0631 \u06a9\u0627\u0631 \u0645\u0647\u0646\u062f\u0633\u06cc \u06a9\u0627\u0645\u067e\u06cc\u0648\u062a\u0631 \u0627\u06cc\u0631\u0627\u0646 \u0686\u0646\u062f \u0622\u06af\u0647\u06cc \u062f\u0627\u0631\u06cc\u0645\u061f",
      "job_postings_synthetic_iran_ce", "100,000",
    ),
    (
      "\u0645\u06cc\u0627\u0646\u06af\u06cc\u0646 \u0631\u0636\u0627\u06cc\u062a \u0627\u0632 \u062f\u0631\u0633 CSE-112 \u0686\u0646\u062f \u0627\u0633\u062a\u061f",
      "student_outcomes_synthetic_iran_ce", "3.4281",
    ),
]
for question, expected, marker in checks:
    payload = json.dumps({"question": question, "dataset_id": ""}).encode("utf-8")
    request = Request("http://127.0.0.1:8018/api/chat", data=payload,
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=60) as response:
        result = json.load(response)
    assert result.get("dataset_id") == expected and marker in result.get("answer", ""), result
    print("PASS: live UI", expected, result.get("trace_id"))
'@
    $Probe | & docker.exe exec -i nexusops-local-ui-1 python -
    if ($LASTEXITCODE -ne 0) { throw "$Phase live chat test failed." }
}

$PausedApps = @()
$MovedApps = @()
$OldStopAttempted = $false
$HAStartAttempted = $false
$Committed = $false
try {
    $null = Get-AliasRows $Source -Original
    Test-AppReads 'source'
    foreach ($P in $Plans) {
        $PausedApps += $P
        Docker stop --timeout 35 $P.Id
    }
    $BeforeAliases = Get-AliasRows $Source -Original
    $BeforeIndices = Get-IndexRows $Source -Original
    $BeforeAliases | Set-Content -LiteralPath (Join-Path $RunDir 'source-aliases.txt') -Encoding utf8
    $BeforeIndices | Set-Content -LiteralPath (Join-Path $RunDir 'source-indices.txt') -Encoding utf8

    $Snapshot = 'ha-cutover-' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss')
    Write-Host "Final snapshot: $Snapshot"
    $Saved = Es-Request $Source "_snapshot/nexusops_local_rehearsal/${Snapshot}?wait_for_completion=true" 'PUT' @{
        include_global_state=$true; partial=$false
    } -Original
    if ($Saved.snapshot.state -ne 'SUCCESS' -or $Saved.snapshot.shards.failed -ne 0 -or
        @($Saved.snapshot.feature_states | Where-Object feature_name -eq 'security').Count -ne 1) {
        throw 'Final snapshot did not complete with security feature state.'
    }
    Assert-SameRows $BeforeAliases (Get-AliasRows $Source -Original) 'Source aliases across snapshot'
    Assert-SameRows $BeforeIndices (Get-IndexRows $Source -Original) 'Source index inventory across snapshot'

    $OldStopAttempted = $true
    Docker stop --timeout 45 $OldId
    $HAStartAttempted = $true
    Docker @FirstStart up -d --no-build --pull never
    $null = Wait-HA $Nodes[0] 3 'green'
    $ClusterIds = @($Nodes | ForEach-Object {
        (Es-Request (Ha-Container $_) '').cluster_uuid
    } | Sort-Object -Unique)
    if ($ClusterIds.Count -ne 1 -or $ClusterIds[0] -eq '_na_') { throw 'Destination cluster identity mismatch.' }
    $ClusterId = $ClusterIds[0]

    # Recreate one node at a time without the first-start bootstrap override.
    foreach ($Node in $Nodes) {
        Docker @HA up -d --no-deps --no-build --pull never $Node
        $null = Wait-HA $Node 3 'green'
        if ((Es-Request (Ha-Container $Node) '').cluster_uuid -ne $ClusterId) {
            throw 'Destination cluster identity changed after removing bootstrap settings.'
        }
    }

    $Destination = Ha-Container $Nodes[0]
    $Repository = Es-Request $Destination '_snapshot/source_migration?verify=false' 'PUT' @{
        type='fs'; settings=@{ location='/mnt/source-snapshots'; readonly=$true }
    }
    if (-not $Repository.acknowledged) { throw 'Read-only repository registration failed.' }

    $Restored = Es-Request $Destination "_snapshot/source_migration/$Snapshot/_restore?wait_for_completion=true" 'POST' @{
        include_global_state=$true; include_aliases=$true; partial=$false
    }
    if ($Restored.snapshot.shards.failed -ne 0 -or $Restored.snapshot.shards.successful -lt 5) {
        throw 'Destination restore reported failed or missing shards.'
    }
    $null = Wait-HA $Nodes[0] 3 'green'
    Assert-SameRows $BeforeAliases (Get-AliasRows $Destination) 'Destination aliases'
    Assert-SameRows $BeforeIndices (Get-IndexRows $Destination) 'Destination index inventory'

    $ApplicationIndices = @(Es-Request $Destination '_cat/indices?format=json&h=index,rep' |
        Where-Object { $_.index -notlike '.*' })
    $Unreplicated = @($ApplicationIndices | Where-Object { $_.rep -eq '0' } |
        ForEach-Object { $_.index })
    if ($Unreplicated.Count) {
        $Updated = Es-Request $Destination (($Unreplicated -join ',') + '/_settings') 'PUT' @{
            index = @{ number_of_replicas = 1 }
        }
        if (-not $Updated.acknowledged) { throw 'Application replica update was not acknowledged.' }
        Write-Host "Enabled one replica for $($Unreplicated.Count) previously unreplicated application indices on the destination."
    }
    $null = Wait-HA $Nodes[0] 3 'green'
    $SecurityShards = @(Es-Request $Destination '_cat/shards/.security?format=json&h=shard,prirep,state,node')
    foreach ($Group in ($SecurityShards | Group-Object shard)) {
        $Copies = @($Group.Group | Where-Object state -eq 'STARTED' |
            Select-Object -ExpandProperty node -Unique)
        if ($Copies.Count -lt 2) { throw 'Security data does not have a started copy on a second node.' }
    }
    if ($SecurityShards.Count -lt 2) { throw 'Could not verify security shard redundancy.' }
    $FailureTestScope = (@($ApplicationIndices | ForEach-Object { $_.index }) + @('.security')) -join ','

    foreach ($Alias in $Expected.Keys) {
        $Count = (Es-Request $Destination "$Alias/_count").count
        if ($Count -ne $Expected[$Alias]) { throw "Unexpected count for ${Alias}: $Count" }
        Write-Host "PASS: $Alias count=$Count"
    }

    foreach ($P in $Plans) {
        $A = $P.Args
        $MovedApps += $P
        Docker @A -f $P.Override up -d --no-deps --no-build --pull never --wait --wait-timeout 90 $P.Service
    }
    Test-AppReads 'normal'
    Test-UiChat 'normal'

    Docker @HA stop --timeout 30 $Nodes[0]
    $null = Wait-HA $Nodes[1] 2 'yellow' $FailureTestScope
    Test-AppReads 'node-stop'
    Test-UiChat 'node-stop'

    Docker @HA start $Nodes[0]
    $Final = Wait-HA $Nodes[0] 3 'green'
    Test-AppReads 'node-rejoined'
    Test-UiChat 'node-rejoined'
    $Committed = $true

    Write-Host "PASS: CUTOVER COMPLETE; nodes=$($Final.number_of_nodes); status=$($Final.status); snapshot=$Snapshot"
    Write-Host "Original Elasticsearch retained stopped; original volume: $OldVolume"
    Write-Host "Active Compose project: $Project; keep Compose overrides: $RunDir"
}
finally {
    if (-not $Committed) {
        if ($HAStartAttempted) {
            try { Docker @HA stop --timeout 30 }
            catch { Write-Warning 'Could not stop destination containers; check Docker memory before restarting the source.' }
        }
        if ($OldStopAttempted) {
            Docker start $OldId
            $Deadline = [DateTime]::UtcNow.AddSeconds(150)
            do {
                $OriginalState = Inspect $OldId
                if ($OriginalState.State.Health.Status -eq 'healthy') { break }
                Start-Sleep -Seconds 3
            } while ([DateTime]::UtcNow -lt $Deadline)
            if ($OriginalState.State.Health.Status -ne 'healthy') {
                throw "Rollback incomplete: original Elasticsearch is not healthy. Original volume: $OldVolume"
            }
        }
        foreach ($P in $PausedApps) {
            if (@($MovedApps | Where-Object { $_.Service -eq $P.Service }).Count) {
                $A = $P.Args
                Docker @A up -d --no-deps --no-build --pull never --wait --wait-timeout 90 $P.Service
            } else {
                Docker start $P.Id
            }
        }
        Write-Warning 'Cutover did not pass. Original configuration restored; verify the UI before resuming writes.'
    }
}
