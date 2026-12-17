#requires -Version 7.2
# Read the extracted distribution as data. Never run files from the delivery.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Folder,
    [Parameter(Mandatory)][ValidatePattern('^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit,
    [Parameter(Mandatory)][ValidatePattern('^[1-9][0-9]*$')][string]$RunId,
    [ValidateSet('refs/heads/fix/portable-v2', 'refs/heads/main')][string]$Ref = 'refs/heads/fix/portable-v2',
    [switch]$Public,
    [switch]$RequireWindowsSignature,
    [string]$ExpectedPublisher,
    [string]$OfflineRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repo = 'Accsy7/fish-toxicology-research'
$workflow = "$repo/.github/workflows/portable.yml"
$root = Get-Item -LiteralPath $Folder -Force
if (-not $root.PSIsContainer -or $root.PSProvider.Name -ne 'FileSystem' -or
    ($root.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Expected an ordinary delivery folder' }
$cli = (Get-Command gh -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
if ($cli.StartsWith($root.FullName + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Use an independently installed GitHub CLI'
}
$flags = @('--repo', $repo, '--source-digest', $Commit, '--source-ref', $Ref,
           '--signer-workflow', $workflow, '--deny-self-hosted-runners')

function Get-DeliveryPath([string]$Name, [switch]$Directory) {
    $item = Get-Item -LiteralPath (Join-Path $root.FullName $Name) -Force
    if ($item.PSIsContainer -ne $Directory.IsPresent -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unexpected file type for $Name" }
    return $item.FullName
}
function Confirm-DeliverySubject([string]$Name) {
    $path = Get-DeliveryPath $Name
    & $cli attestation verify $path @flags | Out-Host
    if ($LASTEXITCODE) { throw "Provenance failed for $Name" }
}
function Confirm-DeliveryHash([string]$Name, [string]$Expected) {
    $path = Get-DeliveryPath $Name
    if ($Expected -cnotmatch '^[0-9a-f]{64}$' -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $Expected) { throw "Digest mismatch for $Name" }
}

if ($OfflineRoot) {
    $trusted = Get-Item -LiteralPath $OfflineRoot -Force
    if ($trusted.PSIsContainer -or $trusted.PSProvider.Name -ne 'FileSystem' -or
        ($trusted.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $trusted.FullName.StartsWith($root.FullName + [IO.Path]::DirectorySeparatorChar,
            [StringComparison]::OrdinalIgnoreCase)) { throw 'Supply an independent trusted root outside the delivery' }
    $flags += @('--bundle', (Get-DeliveryPath 'provenance.jsonl'), '--custom-trusted-root', $trusted.FullName)
}
Confirm-DeliverySubject 'candidate.json'
Confirm-DeliverySubject 'SHA256SUMS.txt'
$manifestFile = Get-DeliveryPath 'candidate.json'
$manifest = Get-Content -LiteralPath $manifestFile -Raw -Encoding UTF8 | ConvertFrom-Json -AsHashtable
if ($manifest.schema -ne 1 -or $manifest.repository -cne $repo -or $manifest.workflow -cne "$workflow@$Ref" -or
    $manifest.version -cne $Version -or $manifest.run -cne $RunId -or $manifest.source -cne $Commit -or
    $manifest.ref -cne $Ref) { throw 'Unexpected candidate identity' }

if ($manifest.windows_authenticode -isnot [bool] -or $manifest.publisher_streams_checked -isnot [bool] -or
    $manifest.private_library_accepted -isnot [bool] -or $manifest.private_library_accepted -or
    $manifest.qualification -cne 'hosted-synthetic') { throw 'Unexpected qualification scope' }
$signed = $manifest.windows_authenticode
if (-not $signed -and ($RequireWindowsSignature -or $ExpectedPublisher -or $Version -cnotmatch '-rc\.')) {
    throw 'A trusted Windows signature is required'
}

$names = @("FishToxicology-Setup-$Version-x64.exe", "FishToxicology-Guide-$Version.pdf", 'Uninstall.exe')
$lines = [IO.File]::ReadAllLines((Get-DeliveryPath 'SHA256SUMS.txt'))
$digest = (Get-FileHash -LiteralPath $manifestFile -Algorithm SHA256).Hash.ToLowerInvariant()
if ($lines.Length -ne 4 -or $lines -cnotcontains "$digest  candidate.json" -or
    $manifest.sha256.Count -ne 3) { throw 'Unexpected candidate checksums' }
foreach ($name in $names) {
    $hash = $manifest.sha256[$name]
    if ($hash -cnotmatch '^[0-9a-f]{64}$' -or $lines -cnotcontains "$hash  $name") {
        throw "Unbound subject $name"
    }
    if ($Public -and $name -eq 'Uninstall.exe') {
        if (Test-Path -LiteralPath (Join-Path $root.FullName $name)) { throw 'Unexpected legacy tool in the public delivery' }
        continue
    }
    Confirm-DeliveryHash $name $hash
    Confirm-DeliverySubject $name
}

$records = Get-DeliveryPath 'records' -Directory
$entries = @(Get-ChildItem -LiteralPath $records -Force)
if ($manifest.records.Count -lt 1 -or $entries.Count -ne $manifest.records.Count) { throw 'Unexpected record count' }
foreach ($name in $manifest.records.Keys) {
    if ($name -cnotmatch '^(?:[a-z][a-z-]*|desktop[.]cdx)[.]json$' -or $entries.Name -cnotcontains $name) {
        throw "Unexpected record name $name"
    }
    Confirm-DeliveryHash "records/$name" $manifest.records[$name]
}
$publisher = $null
if ($signed) {
    if (-not $IsWindows -or $Ref -cne 'refs/heads/main' -or -not $manifest.publisher_streams_checked) {
        throw 'Signed deliveries require Windows, main and the public stream checks'
    }
    $publisher = $manifest.windows_publisher
    if ($publisher -isnot [string] -or [string]::IsNullOrWhiteSpace($publisher) -or
        ($ExpectedPublisher -and $publisher -cne $ExpectedPublisher)) { throw 'Unexpected Windows publisher' }
    if ($entries.Name -cnotcontains 'signing.json') { throw 'Missing signing record' }
    $record = Get-Content -LiteralPath (Get-DeliveryPath 'records/signing.json') -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    if ($record.trusted -isnot [bool] -or -not $record.trusted -or $record.rehearsal -isnot [bool] -or $record.rehearsal -or
        $record.timestamp_required -isnot [bool] -or -not $record.timestamp_required -or
        $record.signer -cnotin @('signpath-foundation','microsoft-artifact-signing') -or
        $record.run -cne $RunId -or $record.commit -cne $Commit -or $record.version -cne $Version -or
        $record.setup -cne $manifest.sha256[$names[0]] -or $record.legacy -cne $manifest.sha256['Uninstall.exe']) {
        throw 'Unexpected Windows signing record'
    }
    foreach ($name in @($names[0], 'Uninstall.exe')) {
        if ($Public -and $name -ceq 'Uninstall.exe') { continue }
        $signature = Get-AuthenticodeSignature -LiteralPath (Get-DeliveryPath $name)
        if ($signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or
            -not $signature.TimeStamperCertificate -or -not $signature.SignerCertificate -or
            $signature.SignerCertificate.Subject -cne $publisher) { throw "Invalid Windows publisher or timestamp for $name" }
    }
}

[pscustomobject]@{
    Version = $Version
    Source = $Commit
    Run = $RunId
    Subjects = if ($Public) { 4 } else { 5 }
    Records = $entries.Count
    Offline = [bool]$OfflineRoot
    WindowsAuthenticode = $signed
    Publisher = $publisher
    PublisherStreams = $manifest.publisher_streams_checked
    PrivateLibraryAccepted = $manifest.private_library_accepted
}
