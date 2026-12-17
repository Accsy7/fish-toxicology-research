# Validate the source again after approvals. Do not trust stale dispatch metadata.
[CmdletBinding()]
param([switch]$Rehearse)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repo = 'Accsy7/fish-toxicology-research'
if ($env:GITHUB_REPOSITORY -cne $repo -or $env:GITHUB_REPOSITORY_ID -cne '1423275641' -or
    $env:GITHUB_REPOSITORY_OWNER_ID -cne '244917899' -or $env:GITHUB_ACTIONS -ne 'true' -or
    $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'Original hosted Windows workflow required'
}

function Confirm-ReleaseHead([string]$Version, [string]$Commit, $Branch, [string[]]$Tags) {
    if ($Version -cnotmatch '^[0-9]{1,5}(\.[0-9]{1,5}){2}(-rc\.[1-9][0-9]{0,4})?\z') { throw 'Invalid release version' }
    if ($Branch.name -cne 'main' -or $Branch.protected -isnot [bool] -or -not $Branch.protected -or
        $Commit -cnotmatch '^[0-9a-f]{40}\z' -or $Branch.commit.sha -cne $Commit) {
        throw 'Protected main is missing or has changed'
    }
    if ("refs/tags/v$Version" -in $Tags) { throw 'Release tag already exists' }
}

function Confirm-SigningReview([object[]]$Reviews) {
    # A bypass, an approval from another run, or a reviewer with the same
    # display name cannot stand in for an approval of this environment.
    $found = 0
    foreach ($review in $Reviews) {
        foreach ($deployment in $review.environments) {
            if ($deployment.name -cne 'windows-signing') { continue }
            if ($review.state -cne 'approved' -or $review.user.login -cne 'Accsy7' -or
                $review.user.id -ne 244917899) { throw 'Unexpected signing reviewer or decision' }
            $found++
        }
    }
    if ($found -ne 1) { throw 'Expected one manual approval for windows-signing' }
}

if ($Rehearse) {
    $sha = 'a' * 40
    $sample = @{name='main'; protected=$true; commit=@{sha=$sha}}
    $version = '2.0.0-rc.11'
    $similar = @("refs/tags/v$($version)0")
    Confirm-ReleaseHead $version $sha $sample $similar
    $cases = @(
        @{Version='bad'; Commit=$sha; Branch=$sample; Tags=$similar; Reason='Invalid release version'}
        @{Version=$version; Commit=('b' * 40); Branch=$sample; Tags=$similar; Reason='Protected main is missing or has changed'}
        @{Version=$version; Commit=$sha; Branch=@{name='main'; protected=$false}; Tags=$similar; Reason='Protected main is missing or has changed'}
        @{Version=$version; Commit=$sha; Branch=$sample; Tags=@("refs/tags/v$version"); Reason='Release tag already exists'}
    )
    foreach ($case in $cases) {
        try { Confirm-ReleaseHead $case.Version $case.Commit $case.Branch $case.Tags }
        catch {
            if ($_.Exception.Message -cne $case.Reason) { throw }
            continue
        }
        throw 'A stale or unsafe signing request was accepted'
    }
    $approval = @{
        state='approved'
        user=@{login='Accsy7'; id=244917899}
        environments=@(@{name='windows-signing'})
    }
    Confirm-SigningReview @($approval)
    foreach ($change in @(
        @{user=@{login='Accsy7'; id=1}},
        @{user=@{login='Other'; id=244917899}},
        @{state='rejected'},
        @{environments=@(@{name='unrelated'})}
    )) {
        $sample = $approval.Clone()
        foreach ($key in $change.Keys) { $sample[$key] = $change[$key] }
        try { Confirm-SigningReview @($sample) }
        catch {
            if ($_.Exception.Message -notin @('Unexpected signing reviewer or decision','Expected one manual approval for windows-signing')) { throw }
            continue
        }
        throw 'An invalid environment approval was accepted'
    }
    try { Confirm-SigningReview @() }
    catch {
        if ($_.Exception.Message -cne 'Expected one manual approval for windows-signing') { throw }
        Write-Host 'SIGNING_SOURCE_REHEARSED four source and five approval rejections, one distinct prefix match'
        return
    }
    throw 'Approval was optional'
}

if ($env:GITHUB_REF -cne 'refs/heads/main' -or $env:GITHUB_REF_PROTECTED -cne 'true' -or
    $env:GITHUB_EVENT_NAME -cne 'workflow_dispatch' -or $env:GITHUB_RUN_ATTEMPT -cne '1' -or
    $env:GITHUB_WORKFLOW_REF -cne "$repo/.github/workflows/portable.yml@refs/heads/main") {
    throw 'Use a fresh manual signing run on protected main'
}
$source = Join-Path $env:RUNNER_TEMP 'unsigned/product/distribution.json'
$staged = Get-Content -LiteralPath $source -Raw -Encoding UTF8 | ConvertFrom-Json
if ($staged.commit -cne $env:GITHUB_SHA -or $staged.private_materials -ne $false -or
    $staged.version -isnot [string] -or $staged.version -cnotmatch '^[0-9]{1,5}(\.[0-9]{1,5}){2}(-rc\.[1-9][0-9]{0,4})?\z') {
    throw 'Unexpected staged identity'
}
$reviews = @(gh api "repos/$repo/actions/runs/$env:GITHUB_RUN_ID/approvals" | ConvertFrom-Json)
if ($LASTEXITCODE) { throw 'Signing review lookup failed' }
Confirm-SigningReview $reviews
$branch = gh api "repos/$repo/branches/main" | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Main branch lookup failed' }
$tags = @(gh api "repos/$repo/git/matching-refs/tags/v$($staged.version)" --jq '.[].ref')
if ($LASTEXITCODE) { throw 'Release tag lookup failed' }
Confirm-ReleaseHead $staged.version $env:GITHUB_SHA $branch $tags
Write-Host "SIGNING_SOURCE_VERIFIED $($staged.version) $env:GITHUB_SHA"
