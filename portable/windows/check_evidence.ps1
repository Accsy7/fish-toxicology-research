#requires -Version 7.2
# Independent, read-only consumer of Actions artifacts on a fresh Windows runner.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_ACTIONS -ne 'true' -or $env:GITHUB_REPOSITORY -cne 'Accsy7/fish-toxicology-research' -or
    $env:GITHUB_REF -cnotin @('refs/heads/fix/portable-v2','refs/heads/main')) { throw 'Hosted release check only' }

$repo = $env:GITHUB_REPOSITORY
$run = $env:GITHUB_RUN_ID
$commit = $env:GITHUB_SHA
if ($env:PROOF_RESULT -ne 'success') {
    $event = Get-Content -LiteralPath $env:GITHUB_EVENT_PATH -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($env:GITHUB_EVENT_NAME -ne 'push' -or $env:PROOF_RESULT -ne 'skipped' -or
        $event.head_commit.message -cnotmatch '\[verify-bundle ([1-9][0-9]{0,17})\]') {
        throw 'An explicit successful source run is required'
    }
    $run = $Matches[1]
    $origin = gh api "repos/$repo/actions/runs/$run" | ConvertFrom-Json
    if ($LASTEXITCODE -or $origin.conclusion -ne 'success' -or $origin.path -cne '.github/workflows/portable.yml' -or
        $origin.head_repository.full_name -cne $repo -or $origin.head_branch -cne $env:GITHUB_REF_NAME -or
        $origin.event -notin @('push','workflow_dispatch') -or $origin.head_sha -cnotmatch '^[a-f0-9]{40}$') {
        throw 'Unexpected source workflow'
    }
    $commit = $origin.head_sha
}
$line = Select-String -LiteralPath "$PSScriptRoot/../desktop/store_v2.py" -CaseSensitive -Pattern '^VERSION = "([^"]+)"$'
$version = $line.Matches[0].Groups[1].Value
$target = Join-Path $env:RUNNER_TEMP 'independent-distribution'
foreach ($artifact in @('desktop-installer','desktop-guide','portable-removal-tool','release-evidence')) {
    gh run download $run --repo $repo --name $artifact --dir $target
    if ($LASTEXITCODE) { throw "Could not obtain $artifact" }
}
$verifier = Join-Path $PSScriptRoot 'verify_evidence.ps1'
$inputFiles = @{ Folder = $target; Commit = $commit; RunId = $run; Version = $version; Ref = $env:GITHUB_REF }
$online = & $verifier @inputFiles
$independent = Join-Path $env:RUNNER_TEMP 'independent-root.jsonl'
gh attestation trusted-root | Set-Content -LiteralPath $independent -Encoding utf8NoBOM
if ($LASTEXITCODE) { throw 'No independent trust root' }
$inputFiles.OfflineRoot = $independent
$offline = & $verifier @inputFiles
if ($online.Records -lt 17 -or $online.Subjects -ne 5 -or $online.Offline -or
    $offline.Subjects -ne 5 -or $online.Records -ne $offline.Records -or -not $offline.Offline) {
    throw 'Incomplete proof'
}
Write-Host "CONSUMER_VERIFIED $version $commit $run $($online.Records) records and 5 subjects, online and offline"

function Confirm-ExpectedRejection([hashtable]$Arguments, [string]$Expected) {
    try { & $verifier @Arguments | Out-Null }
    catch {
        if ($_.Exception.Message -cne $Expected) { throw }
        Write-Host "EXPECTED_REJECTION $Expected"
        return
    }
    throw "Unexpected verification success for $Expected"
}
$different = $inputFiles.Clone()
$different.RunId = "$($different.RunId)0"
Confirm-ExpectedRejection $different 'Unexpected candidate identity'
$different = $inputFiles.Clone()
$different.Public = $true
Confirm-ExpectedRejection $different 'Unexpected legacy tool in the public delivery'
$record = Join-Path $target 'records/desktop.cdx.json'
$original = [IO.File]::ReadAllBytes($record)
[IO.File]::AppendAllText($record, ' ')
Confirm-ExpectedRejection $inputFiles 'Digest mismatch for records/desktop.cdx.json'
[IO.File]::WriteAllBytes($record, $original)
[IO.File]::WriteAllText((Join-Path $target 'records/extra.json'), '{}')
Confirm-ExpectedRejection $inputFiles 'Unexpected record count'
