# Only the release job has an OIDC identity. It never launches the product.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidateSet('Rehearse','Sign','Artifacts','Installed')][string]$Mode)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:RUNNER_OS -ne 'Windows' -or $env:GITHUB_REPOSITORY -cne 'Accsy7/fish-toxicology-research') {
    throw 'Expected the original repository on a disposable Windows runner'
}
$test = $Mode -eq 'Rehearse'
if (-not $test -and ($env:GITHUB_REF -cne 'refs/heads/main' -or $env:GITHUB_REF_PROTECTED -ne 'true' -or
    $env:GITHUB_EVENT_NAME -ne 'workflow_dispatch' -or [string]::IsNullOrWhiteSpace($env:FISH_PUBLISHER) -or
    $env:FISH_PUBLISHER -match 'TEST ONLY|localhost')) {
    throw 'Trusted signing requires protected main, a manual request and an explicit publisher'
}
$work = $env:RUNNER_TEMP
$source = Join-Path $work 'unsigned'
$signed = Join-Path $work 'signed'
$kits = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Windows Kits\10\bin'
$tool = Get-ChildItem -LiteralPath $kits -Directory |
    Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' -and [version]$_.Name -ge [version]'10.0.22621.0' } |
    Sort-Object { [version]$_.Name } -Descending |
    ForEach-Object { Join-Path $_.FullName 'x64\signtool.exe' } |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $tool) { throw 'Current Windows SDK SignTool is required' }
$owned = @('FishToxicology.exe','Restore.exe','Uninstall.exe','software/app/Picker.exe')
$fixtureSubject = 'CN=FishToxicology CI TEST ONLY'
$fixture = $null

function Read-ReleaseManifest([string]$path) {
    $doc = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($doc.commit -cne $env:GITHUB_SHA -or $doc.private_materials -ne $false -or
        $doc.version -cnotmatch '^[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(-rc\.[0-9]{1,5})?\z' -or
        $doc.windows_file_version -cnotmatch '^[0-9]{1,5}(\.[0-9]{1,5}){3}\z') { throw 'Unexpected staging manifest' }
    return $doc
}

function Confirm-FileSignature([string]$path) {
    $sig = Get-AuthenticodeSignature -LiteralPath $path
    if (-not $sig.SignerCertificate -or $sig.SignatureType -ne 'Authenticode') {
        throw "Missing embedded Authenticode signature on $path"
    }
    if ($test) {
        if ($sig.SignerCertificate.Thumbprint -cne $fixture.Thumbprint -or
            $sig.SignerCertificate.Subject -cne $fixtureSubject -or $sig.Status -notin @('NotTrusted','UnknownError')) {
            throw "Rehearsal signature is absent, damaged or trusted: $($sig.Status)"
        }
        & $tool verify /pa /all $path *> $null
        if ($LASTEXITCODE -eq 0) { throw 'Disposable signer passed Windows trust policy' }
        $global:LASTEXITCODE = 0
        return
    }
    if ($sig.Status -ne 'Valid' -or -not $sig.TimeStamperCertificate -or
        $sig.SignerCertificate.Subject -cne $env:FISH_PUBLISHER) {
        throw 'Invalid signature, missing timestamp or unexpected publisher'
    }
    & $tool verify /pa /all /tw $path
    if ($LASTEXITCODE -ne 0) { throw 'Windows trust policy rejected the file or returned a warning' }
}

function Confirm-InstalledSignatures([string]$root) {
    foreach ($rel in ($owned + @('maintenance/unins000.exe'))) {
        Confirm-FileSignature (Join-Path $root $rel)
    }
}

if ($Mode -eq 'Installed' -or $Mode -eq 'Artifacts') {
    $product = if ($Mode -eq 'Installed') { Join-Path $work 'desktop' } else { $signed }
    $manifest = Read-ReleaseManifest (Join-Path $product 'product/distribution.json')
    if ($Mode -eq 'Installed') {
        Confirm-InstalledSignatures (Join-Path $env:LOCALAPPDATA "Programs/FishToxicology/$($manifest.version)")
    } else {
        Confirm-FileSignature (Join-Path $product 'legacy/Uninstall.exe')
        Confirm-FileSignature (Join-Path $product "dist/FishToxicology-Setup-$($manifest.version)-x64.exe")
    }
    return
}

# Pin the package bytes independently of the transport. The rehearsal uses the
# same SDK check but never logs in, contacts a signing account or exports a key.
if (-not (dotnet --list-runtimes | Select-String '^Microsoft.NETCore.App 10\.')) { throw 'Missing x64 .NET 10 runtime' }
$client = Join-Path $work 'microsoft.artifactsigning.client.1.0.151.nupkg'
Invoke-WebRequest -Uri 'https://api.nuget.org/v3-flatcontainer/microsoft.artifactsigning.client/1.0.151/microsoft.artifactsigning.client.1.0.151.nupkg' -OutFile $client -MaximumRetryCount 2 -TimeoutSec 90
$expected = 'BvPApD/Bxbzj2uf8qBYJ0wPoZYvAySHfrsIMZ2JkMQXy7NdTbQ81Gs71A0n/tOYOIWk3xpKY3YVZ1VtH0jcZhQ=='
if ((Get-FileHash -LiteralPath $client -Algorithm SHA512).Hash -cne [Convert]::ToHexString([Convert]::FromBase64String($expected))) {
    throw 'Artifact Signing client digest mismatch'
}
$clientDir = Join-Path $work 'signing-sdk'
[IO.Compression.ZipFile]::ExtractToDirectory($client,$clientDir)
$dlib = @(Get-ChildItem -LiteralPath $clientDir -Recurse -File -Filter 'Azure.CodeSigning.Dlib.dll' |
    Where-Object { $_.Directory.Name -eq 'x64' })
if ($dlib.Count -ne 1) { throw 'Expected exactly one x64 signing client' }
Write-Host "Verified Microsoft.ArtifactSigning.Client 1.0.151 SHA-512 and x64 client layout"
$tree = Join-Path $source 'product'
$manifestPath = Join-Path $tree 'distribution.json'
$manifest = Read-ReleaseManifest $manifestPath
$version = $manifest.version
$legacy = Join-Path $source 'legacy/Uninstall.exe'
$files = @{}
foreach ($entry in $manifest.files) {
    if ($entry.path -match '(^|/)\.\.?(/|$)|[:\\]|^/' -or $files.ContainsKey($entry.path)) { throw 'Invalid manifest path' }
    $path = Join-Path $tree $entry.path
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $entry.sha256 -or
        (Get-Item -LiteralPath $path).Length -ne $entry.bytes) { throw "Changed input $($entry.path)" }
    $files[$entry.path] = $entry
}
$objects = @(Get-ChildItem -LiteralPath $tree -Force -Recurse)
if (($objects | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) -or
    @($objects | Where-Object { -not $_.PSIsContainer }).Count -ne $files.Count+1) { throw 'Unexpected payload' }
foreach ($rel in $owned) { if (-not $files.ContainsKey($rel)) { throw 'Incomplete set of program inputs' } }

try {
    if ($test) {
        if ($env:ACTIONS_ID_TOKEN_REQUEST_URL) { throw 'No OIDC permissions allowed for the rehearsal' }
        $fixture = New-SelfSignedCertificate -Type CodeSigningCert -Subject $fixtureSubject -KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -KeyExportPolicy NonExportable -NotAfter (Get-Date).AddHours(3) -CertStoreLocation 'Cert:\CurrentUser\My'
        $options = @('sign','/fd','SHA256','/s','My','/sha1',$fixture.Thumbprint)
    } else {
        if ($env:FISH_ENDPOINT -cnotmatch '^https://[a-z0-9]+\.codesigning\.azure\.net/?$' -or
            $env:FISH_ACCOUNT -notmatch '^[A-Za-z0-9-]+$' -or $env:FISH_PROFILE -notmatch '^[A-Za-z0-9_.-]+$') {
            throw 'Missing or invalid Artifact Signing configuration'
        }
        $metadata = Join-Path $work 'metadata.json'
        [ordered]@{
            Endpoint=$env:FISH_ENDPOINT
            CodeSigningAccountName=$env:FISH_ACCOUNT
            CertificateProfileName=$env:FISH_PROFILE
            CorrelationId="actions-$env:GITHUB_RUN_ID-$env:GITHUB_RUN_ATTEMPT"
            ExcludeCredentials=@('EnvironmentCredential','ManagedIdentityCredential','WorkloadIdentityCredential',
                'SharedTokenCacheCredential','VisualStudioCredential','VisualStudioCodeCredential',
                'AzurePowerShellCredential','AzureDeveloperCliCredential','InteractiveBrowserCredential')
        } | ConvertTo-Json | Set-Content -LiteralPath $metadata -Encoding utf8NoBOM
        $env:AZURE_TOKEN_CREDENTIALS = 'AzureCliCredential'
        $options = @('sign','/fd','SHA256','/tr','http://timestamp.acs.microsoft.com','/td','SHA256',
            '/dlib',$dlib[0].FullName,'/dmdf',$metadata)
    }
    function Invoke-FileSigning([string]$file) {
        if ((Get-AuthenticodeSignature -LiteralPath $file).Status -ne 'NotSigned') {
            throw 'Refusing to replace a pre-existing signature'
        }
        & $tool @options $file
        if ($LASTEXITCODE -ne 0) { throw 'SignTool failed or reported a warning' }
        Confirm-FileSignature $file
    }
    foreach ($rel in $owned) {
        $path = Join-Path $tree $rel
        Invoke-FileSigning $path
        $files[$rel].sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        $files[$rel].bytes = (Get-Item -LiteralPath $path).Length
    }
    Invoke-FileSigning $legacy
    $manifest | ConvertTo-Json -Depth 12 -Compress | Set-Content -LiteralPath $manifestPath -Encoding utf8NoBOM
    # Inno calls this fixed tool for the native uninstaller and then Setup.
    # No free-form executable, command line, file list or input paths from a dispatch.
    $parts = foreach ($arg in (@($tool) + $options)) {
        if ($arg -match '[\r\n"$]') { throw 'Unexpected SignTool argument' }
        if ($arg -match '\s') { '$q' + $arg + '$q' } else { $arg }
    }
    $command = '/SFishRelease=' + ($parts -join ' ') + ' $f'
    $iscc = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Inno Setup 6\ISCC.exe'
    $recipe = Join-Path $work 'setup.iss'
    Get-Content -LiteralPath (Join-Path $PSScriptRoot 'setup.iss') -Raw -Encoding UTF8 | Set-Content -LiteralPath $recipe -Encoding utf8BOM
    $fileVersion = $manifest.windows_file_version
    $out = New-Item -ItemType Directory -Path (Join-Path $work 'sealed-output')
    & $iscc '/Q' '/DSignWindows=1' $command "/DBuildVersion=$version" "/DFileVersion=$fileVersion" "/DBuildRoot=$tree" "/DBuildOutput=$($out.FullName)" "/DBuildArt=$source" $recipe
    if ($LASTEXITCODE -ne 0) { throw 'Signed Inno compilation failed' }
    $setup = Join-Path $out.FullName "FishToxicology-Setup-$version-x64.exe"
    Confirm-FileSignature $setup
    & (Join-Path $PSScriptRoot 'check_file_versions.ps1') -Root $tree -Setup $setup -Legacy $legacy
    $record = [ordered]@{
        schema=1
        commit=$env:GITHUB_SHA
        run=$env:GITHUB_RUN_ID
        version=$version
        windows_file_version=$fileVersion
        rehearsal=$test
        trusted=(-not $test)
        timestamp_required=(-not $test)
        sdk='Microsoft.ArtifactSigning.Client/1.0.151'
        signer=$(if ($test) { 'disposable-untrusted' } else { 'microsoft-artifact-signing' })
        digest='SHA256'
        setup=(Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
        legacy=(Get-FileHash -LiteralPath $legacy -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    if ($test) {
        $install = Join-Path $env:LOCALAPPDATA "Programs/FishToxicology/$version"
        if (Test-Path -LiteralPath $install) { throw 'Unexpected installed copy' }
        $arguments = @('/VERYSILENT','/SUPPRESSMSGBOXES','/SP-','/NORESTART')
        $process = Start-Process -FilePath $setup -WindowStyle Hidden -ArgumentList $arguments -Wait -PassThru
        if ($process.ExitCode -ne 0) { throw "Test-only setup failed: $($process.ExitCode)" }
        Confirm-InstalledSignatures $install
        & (Join-Path $PSScriptRoot 'check_file_versions.ps1') -Root $install -Setup $setup -Legacy $legacy -NativeUninstaller (Join-Path $install 'maintenance/unins000.exe')
        if ((Get-FileHash -LiteralPath (Join-Path $install 'distribution.json')).Hash -ne (Get-FileHash -LiteralPath $manifestPath).Hash) {
            throw 'Installed manifest does not match the signed staging set'
        }
        foreach ($entry in $manifest.files) {
            if ((Get-FileHash -LiteralPath (Join-Path $install $entry.path)).Hash -ne $entry.sha256) {
                throw 'Rehearsal did not retain the signed file set'
            }
        }
        $bad = Join-Path $work 'damaged-signature.exe'
        $data = [IO.File]::ReadAllBytes($legacy)
        $data[64] = $data[64] -bxor 1
        [IO.File]::WriteAllBytes($bad,$data)
        if ((Get-AuthenticodeSignature -LiteralPath $bad).Status -ne 'HashMismatch') {
            throw 'Modified signed bytes were not identified as damaged'
        }
        $process = Start-Process -FilePath (Join-Path $install 'maintenance/unins000.exe') -WindowStyle Hidden -ArgumentList $arguments -Wait -PassThru
        if ($process.ExitCode -ne 0 -or (Test-Path -LiteralPath (Join-Path $install 'FishToxicology.exe'))) {
            throw 'Test-only uninstall failed'
        }
        $record['tampering_detected']=$true
        $record['untrusted_rejected']=$true
        $record['installed_uninstaller_checked']=$true
        Write-Host 'PASS: seven test-only signatures, no trusted root, altered signature rejected, installed and removed'
    } else {
        foreach ($child in @('product','dist','legacy')) {
            New-Item -ItemType Directory -Path (Join-Path $signed $child) | Out-Null
        }
        Copy-Item -LiteralPath $setup -Destination (Join-Path $signed 'dist')
        Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $signed 'product')
        Copy-Item -LiteralPath $legacy -Destination (Join-Path $signed 'legacy')
    }
    $record | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $work 'signing.json') -Encoding utf8NoBOM
} finally {
    if ($test -and $fixture -and $fixture.Thumbprint -match '^[A-F0-9]{40}$' -and $fixture.Subject -ceq $fixtureSubject) {
        Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($fixture.Thumbprint)" -DeleteKey -Force
    }
}
