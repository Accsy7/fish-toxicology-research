# Validate selected non-secret settings before any Azure login. Never fetch a token here.
[CmdletBinding()]
param([switch]$Rehearse)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:GITHUB_REPOSITORY -cne 'Accsy7/fish-toxicology-research' -or
    $env:GITHUB_REPOSITORY_ID -cne '1423275641' -or $env:GITHUB_REPOSITORY_OWNER_ID -cne '244917899') {
    throw 'Verify the repository identity and its immutable OIDC subject before signing'
}
function Confirm-SigningSettings([hashtable]$Values) {
    foreach ($key in @('AZURE_CLIENT_ID','AZURE_TENANT_ID','AZURE_SUBSCRIPTION_ID')) {
        $id = [guid]::Empty
        $value = [string]$Values[$key]
        if ($value.Length -ne 36 -or -not [guid]::TryParseExact($value, 'D', [ref]$id) -or $id -eq [guid]::Empty) {
            throw "Missing or malformed $key"
        }
    }
    if ($Values.FISH_ENDPOINT -cnotmatch '\Ahttps://[a-z0-9]+\.codesigning\.azure\.net/?\z') {
        throw 'Set the regional Microsoft HTTPS endpoint in FISH_ENDPOINT'
    }
    if ($Values.FISH_ACCOUNT -cnotmatch '\A[A-Za-z0-9-]+\z' -or $Values.FISH_PROFILE -cnotmatch '\A[A-Za-z0-9_.-]+\z') {
        throw 'Check the Artifact Signing account and certificate profile'
    }
    $subject = [string]$Values.FISH_PUBLISHER
    if ($subject -notmatch '(?:^|,\s*)CN=\S' -or $subject.Trim() -cne $subject -or $subject -match '[\x00-\x1f]|TEST ONLY|localhost') {
        throw 'Use the complete public certificate subject in FISH_PUBLISHER'
    }
}

if ($Rehearse) {
    if ($env:ACTIONS_ID_TOKEN_REQUEST_URL) { throw 'No identity permissions allowed during rehearsal' }
    $inputs = @{
        AZURE_CLIENT_ID = '11111111-1111-1111-1111-111111111111'
        AZURE_TENANT_ID = '22222222-2222-2222-2222-222222222222'
        AZURE_SUBSCRIPTION_ID = '33333333-3333-3333-3333-333333333333'
        FISH_ACCOUNT = 'sample-account'
        FISH_PROFILE = 'sample-profile'
        FISH_ENDPOINT = 'https://eus.codesigning.azure.net/'
        FISH_PUBLISHER = 'CN=Example, O=Example, C=US'
    }
    Confirm-SigningSettings $inputs
    $invalid = @{
        AZURE_CLIENT_ID = @('', 'not-a-guid')
        AZURE_TENANT_ID = @('00000000-0000-0000-0000-000000000000')
        AZURE_SUBSCRIPTION_ID = @('')
        FISH_ACCOUNT = @('', 'account/path')
        FISH_PROFILE = @('', 'profile#x')
        FISH_ENDPOINT = @('http://eus.codesigning.azure.net', 'https://eus.codesigning.azure.net.example.org/', 'https://eus.codesigning.azure.net/?token=sample')
        FISH_PUBLISHER = @('', 'CN=TEST ONLY', 'Example')
    }
    $count = 0
    foreach ($key in $invalid.Keys) {
        foreach ($bad in $invalid[$key]) {
            $sample = $inputs.Clone()
            $sample[$key] = $bad
            try { Confirm-SigningSettings $sample } catch { $count++; continue }
            throw "Expected invalid $key to be rejected"
        }
    }
    Write-Host "SIGNING_PREFLIGHT_REHEARSED $count invalid settings rejected, no Azure login"
    return
}
if ($env:GITHUB_REF -cne 'refs/heads/main' -or $env:GITHUB_REF_PROTECTED -ne 'true' -or
    $env:GITHUB_EVENT_NAME -cne 'workflow_dispatch' -or
    $env:GITHUB_WORKFLOW_REF -cne 'Accsy7/fish-toxicology-research/.github/workflows/portable.yml@refs/heads/main') {
    throw 'Only a manual signing run on protected main may request cloud access'
}
Confirm-SigningSettings @{
    AZURE_CLIENT_ID = $env:AZURE_CLIENT_ID
    AZURE_TENANT_ID = $env:AZURE_TENANT_ID
    AZURE_SUBSCRIPTION_ID = $env:AZURE_SUBSCRIPTION_ID
    FISH_ENDPOINT = $env:FISH_ENDPOINT
    FISH_ACCOUNT = $env:FISH_ACCOUNT
    FISH_PROFILE = $env:FISH_PROFILE
    FISH_PUBLISHER = $env:FISH_PUBLISHER
}
Write-Host 'Signing settings passed syntax and repository checks. Azure authorization is still required.'
