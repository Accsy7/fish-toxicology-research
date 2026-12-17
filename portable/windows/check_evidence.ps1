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
$ref = $env:GITHUB_REF
if ($env:PROOF_RESULT -ne 'success') {
    $event = Get-Content -LiteralPath $env:GITHUB_EVENT_PATH -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($env:GITHUB_EVENT_NAME -ne 'push' -or $env:PROOF_RESULT -ne 'skipped' -or
        $event.head_commit.message -cnotmatch '\[verify-bundle ([1-9][0-9]{0,17})\]') {
        throw 'An explicit successful source run is required'
    }
    $run = $Matches[1]
    $origin = gh api "repos/$repo/actions/runs/$run" | ConvertFrom-Json
    if ($LASTEXITCODE -or $origin.conclusion -ne 'success' -or $origin.path -cne '.github/workflows/portable.yml' -or
        $origin.head_repository.full_name -cne $repo -or $origin.head_branch -cnotin @('fix/portable-v2','main') -or
        $origin.event -notin @('push','workflow_dispatch') -or $origin.head_sha -cnotmatch '^[a-f0-9]{40}$') {
        throw 'Unexpected source workflow'
    }
    $commit = $origin.head_sha
    $ref = "refs/heads/$($origin.head_branch)"
}
$line = Select-String -LiteralPath "$PSScriptRoot/../desktop/store_v2.py" -CaseSensitive -Pattern '^VERSION = "([^"]+)"$'
$version = $line.Matches[0].Groups[1].Value
$target = Join-Path $env:RUNNER_TEMP 'independent-distribution'
foreach ($artifact in @('desktop-installer','desktop-guide','portable-removal-tool','release-evidence')) {
    gh run download $run --repo $repo --name $artifact --dir $target
    if ($LASTEXITCODE) { throw "Could not obtain $artifact" }
}
if ($env:PROOF_RESULT -ne 'success') {
    # Select a version for historical checks only. The signed workflow, source
    # SHA, ref and run are independently pinned above, then verified below.
    $previous = Get-Content -LiteralPath (Join-Path $target 'candidate.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($previous.version -isnot [string] -or $previous.version -cnotmatch '^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?\z') {
        throw 'Invalid historical version'
    }
    $version = $previous.version
}
$verifier = Join-Path $PSScriptRoot 'verify_evidence.ps1'
$inputFiles = @{ Folder = $target; Commit = $commit; RunId = $run; Version = $version; Ref = $ref }
if ($env:PROOF_RESULT -eq 'success' -and $env:REQUIRE_WINDOWS -eq 'true') {
    if (-not $env:FISH_PUBLISHER) { throw 'Missing publisher' }
    $inputFiles.RequireWindowsSignature = $true
    $inputFiles.ExpectedPublisher = $env:FISH_PUBLISHER
}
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
if (-not $online.WindowsAuthenticode) {
    $different = $inputFiles.Clone()
    $different.RequireWindowsSignature = $true
    Confirm-ExpectedRejection $different 'A trusted Windows signature is required'
} else {
    $different = $inputFiles.Clone()
    $different.ExpectedPublisher = 'CN=Unexpected Publisher'
    Confirm-ExpectedRejection $different 'Unexpected Windows publisher'
}
$record = Join-Path $target 'records/desktop.cdx.json'
$original = [IO.File]::ReadAllBytes($record)
try {
    [IO.File]::AppendAllText($record, ' ')
    Confirm-ExpectedRejection $inputFiles 'Digest mismatch for records/desktop.cdx.json'
} finally { [IO.File]::WriteAllBytes($record, $original) }
$extra = Join-Path $target 'records/extra.json'
try {
    [IO.File]::WriteAllText($extra, '{}')
    Confirm-ExpectedRejection $inputFiles 'Unexpected record count'
} finally { Remove-Item -LiteralPath $extra }

if ($online.PublisherStreams) {
    python -I -B -X utf8 "$PSScriptRoot/prepare_delivery.py"
    if ($LASTEXITCODE) { throw 'Delivery assembly failed' }
    $publicFiles = $inputFiles.Clone()
    $publicFiles.Public = $true
    $publicFiles.Folder = Join-Path $env:RUNNER_TEMP 'public-readback'
    $public = & $verifier @publicFiles
    if ($public.Subjects -ne 4 -or $public.Records -ne $online.Records -or -not $public.Offline -or
        $public.WindowsAuthenticode -ne $online.WindowsAuthenticode -or $public.PrivateLibraryAccepted) {
        throw 'Incomplete public delivery'
    }
    Write-Host "PUBLIC_DOWNLOAD_SET_VERIFIED $version $commit $run $($public.Records) records and 4 subjects"
    if ($env:PROOF_RESULT -eq 'success') {
        'ready=yes' | Add-Content -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8NoBOM
    }
}
