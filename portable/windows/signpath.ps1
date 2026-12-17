# A SignPath request is always tied to an artifact from the same GitHub run.
# No signing credentials are read here. The official action receives the submitter token.
[CmdletBinding()]
param([Parameter(Mandatory)][ValidateSet('Prepare','Pack','Collect','Rehearse')][string]$Stage)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:GITHUB_REPOSITORY -cne 'Accsy7/fish-toxicology-research' -or
    $env:GITHUB_REPOSITORY_ID -cne '1423275641' -or $env:GITHUB_REPOSITORY_OWNER_ID -cne '244917899' -or
    $env:ACTIONS_ID_TOKEN_REQUEST_URL -or $env:SIGNPATH_API_TOKEN) {
    throw 'Use the original Windows workflow without OIDC or a token in the build environment'
}
$rehearsal = $Stage -ceq 'Rehearse'
$work = Join-Path $env:RUNNER_TEMP 'signpath'
$source = Join-Path $env:RUNNER_TEMP 'unsigned'
$tree = Join-Path $work 'product'
$cache = Join-Path $work 'cache'
$payload = Join-Path $work 'payload'
$returned = Join-Path $work 'payload-signed'
$installer = Join-Path $work 'installer'
$completed = Join-Path $work 'installer-signed'
$recipe = Join-Path $work 'setup.iss'
$versions = Join-Path $PSScriptRoot 'check_file_versions.ps1'
$iscc = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Inno Setup 6\ISCC.exe'
$tool = Get-ChildItem (Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Windows Kits\10\bin') -Directory |
    Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' -and [version]$_.Name -ge [version]'10.0.22621.0' } |
    Sort-Object { [version]$_.Name } -Descending | ForEach-Object { Join-Path $_.FullName 'x64\signtool.exe' } |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $tool) { throw 'Missing Windows SDK SignTool' }
$fixture = $null
$subject = 'CN=FishToxicology SignPath CI TEST ONLY'
$doc = Get-Content -LiteralPath (Join-Path $source 'product/distribution.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$version = $doc.version
$fileVersion = $doc.windows_file_version
if ($doc.commit -cne $env:GITHUB_SHA -or $doc.private_materials -ne $false -or
    $version -cnotmatch '^\d{1,5}\.\d{1,5}\.\d{1,5}(-rc\.\d{1,5})?\z' -or
    $fileVersion -cnotmatch '^\d{1,5}(\.\d{1,5}){3}\z') { throw 'Unexpected staging manifest' }
$setupName = "FishToxicology-Setup-$version-x64.exe"
$programs = [ordered]@{
    'FishToxicology.exe' = 'FishToxicology.exe'
    'Restore.exe' = 'Restore.exe'
    'Uninstall.exe' = 'Uninstall.exe'
    'Picker.exe' = 'software/app/Picker.exe'
}
$names = @($programs.Keys) + @('LegacyUninstall.exe','NativeUninstaller.exe')
$legacy = Join-Path $source 'legacy/Uninstall.exe'
$manifest = Join-Path $tree 'distribution.json'

function Confirm-ServiceSettings {
    if ($env:GITHUB_REF -cne 'refs/heads/main' -or $env:GITHUB_REF_PROTECTED -cne 'true' -or
        $env:GITHUB_EVENT_NAME -cne 'workflow_dispatch' -or $env:FISH_SIGNPATH_ALLOWED -cne 'true' -or
        $env:FISH_PUBLISHER -cnotmatch '(?:^|,\s*)CN=\S' -or $env:FISH_PUBLISHER -notmatch 'SignPath Foundation' -or
        $env:FISH_PUBLISHER -match '[\x00-\x1f]|TEST ONLY|localhost' -or
        [version]$fileVersion -le [version]'2.0.0.10') {
        throw 'Requires a new version, protected main, full qualification, explicit approval and exact Foundation publisher'
    }
    $id = [guid]::Empty
    if (-not [guid]::TryParseExact($env:SIGNPATH_ORGANIZATION_ID,'D',[ref]$id) -or $id -eq [guid]::Empty) {
        throw 'Check the SignPath organization ID'
    }
    foreach ($key in @('SIGNPATH_PROJECT','SIGNPATH_POLICY','SIGNPATH_PAYLOAD','SIGNPATH_INSTALLER')) {
        if ([Environment]::GetEnvironmentVariable($key) -cnotmatch '^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\z') { throw "Invalid $key" }
    }
    if ($env:SIGNPATH_PAYLOAD -eq $env:SIGNPATH_INSTALLER) { throw 'Use different artifact configurations' }
}
if (-not $rehearsal) { Confirm-ServiceSettings }

function Assert-Template([string]$group, [string[]]$allowed) {
    # Check the exact local templates before staging. SignPath enforces the
    # corresponding approved configuration on the service as well.
    $path = Join-Path $PSScriptRoot "signpath/$group.xml"
    $xml = [System.Xml.Linq.XDocument]::Load($path)
    $ns = '{http://signpath.io/artifact-configuration/v1}'
    $root = $xml.Root
    $parts = @($root.Elements())
    if ($root.Name.ToString() -cne ($ns+'artifact-configuration') -or $parts.Count -ne 2 -or
        $parts[0].Name.ToString() -cne ($ns+'parameters') -or $parts[1].Name.ToString() -cne ($ns+'zip-file') -or
        $parts[0].HasAttributes -or $parts[1].HasAttributes) { throw 'Unexpected signing template root' }
    $parameters = @($parts[0].Elements())
    if ($parameters.Count -ne 1 -or $parameters[0].Name.ToString() -cne ($ns+'parameter') -or
        @($parameters[0].Attributes()).Count -ne 2 -or $parameters[0].Attribute('name').Value -cne 'version' -or
        $parameters[0].Attribute('required').Value -cne 'true') { throw 'Version parameter must be mandatory' }
    $members = @($parts[1].Elements())
    if ($members.Count -ne $allowed.Count) { throw 'Wrong signing template size' }
    for ($i=0; $i -lt $members.Count; $i++) {
        $m = $members[$i]
        $ops = @($m.Elements())
        if ($m.Name.ToString() -cne ($ns+'pe-file') -or @($m.Attributes()).Count -ne 3 -or
            $m.Attribute('path').Value -cne $allowed[$i] -or $m.Attribute('product-name').Value -cne 'FishToxicology Desktop' -or
            $m.Attribute('product-version').Value -cne '${version}' -or $ops.Count -ne 1 -or
            $ops[0].Name.ToString() -cne ($ns+'authenticode-sign') -or $ops[0].HasAttributes -or $ops[0].HasElements) {
            throw 'Signing template must require exact names, product identity and Authenticode'
        }
    }
}
Assert-Template 'payload' $names
Assert-Template 'installer' @('Setup.exe')

function Assert-Files([string]$root, [string[]]$allowed) {
    $contents = @(Get-ChildItem -LiteralPath $root -Force)
    if ((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Linked root' }
    if ($contents.Count -ne $allowed.Count) { throw 'Unexpected artifact count' }
    foreach ($file in $contents) {
        if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            $file.Name -cnotin $allowed) { throw 'Unexpected artifact member' }
    }
}
function Assert-Input {
    $root = Join-Path $source 'product'
    $all = @(Get-ChildItem -LiteralPath $source -Force -Recurse)
    if ($all | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) { throw 'Linked input' }
    if (@($all | Where-Object { -not $_.PSIsContainer }).Count -ne $doc.files.Count+4) { throw 'Unexpected staging contents' }
    $index = @{}
    foreach ($entry in $doc.files) {
        if ($entry.path -match '(^|/)\.\.?(/|$)|[:\\]|^/|//$' -or $index.ContainsKey($entry.path)) { throw 'Invalid manifest path' }
        $f = Join-Path $root $entry.path
        if ((Get-FileHash -LiteralPath $f).Hash -ne $entry.sha256 -or (Get-Item -LiteralPath $f).Length -ne $entry.bytes) {
            throw 'Input digest mismatch'
        }
        $index[$entry.path] = $true
    }
    foreach ($rel in $programs.Values) { if (-not $index.ContainsKey($rel)) { throw 'Missing program' } }
    foreach ($rel in @('setup-side.bmp','setup-mark.bmp','legacy/Uninstall.exe')) {
        if (-not (Test-Path -LiteralPath (Join-Path $source $rel) -PathType Leaf)) { throw 'Incomplete installer inputs' }
    }
}
function Invoke-Inno([switch]$First) {
    $out = Join-Path $work $(if ($First) { 'first' } else { 'dist' })
    New-Item -ItemType Directory -Path $out | Out-Null
    $compilerLog = & $iscc '/Q' "/DSignPathCache=$cache" "/DBuildVersion=$version" "/DFileVersion=$fileVersion" "/DBuildRoot=$tree" "/DBuildOutput=$out" "/DBuildArt=$source" $recipe 2>&1
    $code = $LASTEXITCODE
    if ($First -and $code -ne 0 -and ($compilerLog -join ' ') -match 'Signed uninstaller mode is enabled' -and
        ($compilerLog -join ' ') -match [regex]::Escape($cache)) {
        Write-Host 'ISCC emitted the external signing input. The final compile must succeed.'
    } elseif ($code -ne 0 -or $First) {
        $compilerLog | ForEach-Object { Write-Host $_ }
        throw "Unexpected ISCC result $code"
    }
    if ($First) {
        # ISCC stops on first use of an empty SignedUninstallerDir. Only this
        # unsigned cache entry is used, and a second successful build is mandatory.
        $global:LASTEXITCODE = 0
    }
}
function Get-NativePath {
    $files = @(Get-ChildItem -LiteralPath $cache -Force)
    if ($files.Count -ne 1 -or $files[0].Name -cnotmatch '^uninst-[0-9.]+-[0-9a-fA-F]+\.e(32|64)\z') { throw 'Expected one Inno uninstaller' }
    Assert-Files $cache @($files[0].Name)
    return $files[0].FullName
}
function New-Payload {
    Assert-Input
    foreach ($dir in @($work,$cache,$payload)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    Copy-Item -LiteralPath (Join-Path $source 'product') -Destination $tree -Recurse
    Get-Content -LiteralPath (Join-Path $PSScriptRoot 'setup.iss') -Raw -Encoding UTF8 | Set-Content -LiteralPath $recipe -Encoding utf8BOM
    Invoke-Inno -First
    $native = Get-NativePath
    & $versions -Root $tree -Legacy $legacy -NativeUninstaller $native
    foreach ($k in $programs.Keys) { Copy-Item -LiteralPath (Join-Path $tree $programs[$k]) -Destination (Join-Path $payload $k) }
    Copy-Item -LiteralPath $legacy -Destination (Join-Path $payload 'LegacyUninstall.exe')
    Copy-Item -LiteralPath $native -Destination (Join-Path $payload 'NativeUninstaller.exe')
    Assert-Files $payload $names
    foreach ($k in $names) {
        if ((Get-AuthenticodeSignature -LiteralPath (Join-Path $payload $k)).Status -ne 'NotSigned') { throw 'Input already signed' }
    }
    if (-not $rehearsal) { "version=$version" >> $env:GITHUB_OUTPUT }
}
function Confirm-Signature([string]$path) {
    $s = Get-AuthenticodeSignature -LiteralPath $path
    if (-not $s.SignerCertificate -or $s.SignatureType -ne 'Authenticode') { throw 'Missing embedded signature' }
    if ($rehearsal) {
        if ($s.SignerCertificate.Thumbprint -cne $fixture.Thumbprint -or $s.SignerCertificate.Subject -cne $subject -or
            $s.Status -notin @('NotTrusted','UnknownError')) { throw 'Invalid rehearsal certificate or signature' }
        & $tool verify /pa /all $path *> $null
        if ($LASTEXITCODE -eq 0) { throw 'Temporary signer must not be trusted' }
        $global:LASTEXITCODE = 0
    } else {
        if ($s.Status -ne 'Valid' -or -not $s.TimeStamperCertificate -or $s.SignerCertificate.Subject -cne $env:FISH_PUBLISHER) {
            throw 'Missing timestamp, unexpected publisher or invalid signature'
        }
        & $tool verify /pa /all /tw $path
        if ($LASTEXITCODE -ne 0) { throw 'Windows trust policy did not pass cleanly' }
    }
}
function Assert-SameProgram([string]$before, [string]$after) {
    # The only permitted PE changes are checksum, certificate directory, zero
    # alignment padding and an appended certificate table. Compare the overlay too.
    $a = [IO.File]::ReadAllBytes($before)
    $b = [IO.File]::ReadAllBytes($after)
    $pe = [BitConverter]::ToInt32($a,60)
    if ($pe -lt 64 -or [BitConverter]::ToUInt32($a,$pe) -ne 0x4550) { throw 'Invalid PE' }
    $opt = $pe + 24
    $cert = $opt + $(switch ([BitConverter]::ToUInt16($a,$opt)) {
        267 { 128 }
        523 { 144 }
        default { throw 'Unknown optional header' }
    })
    $offset = [BitConverter]::ToUInt32($b,$cert)
    $size = [BitConverter]::ToUInt32($b,($cert+4))
    if ([BitConverter]::ToUInt64($a,$cert) -ne 0 -or $offset -ne (($a.Length+7) -band (-8)) -or
        $size -lt 8 -or [long]$offset+$size -ne $b.Length) { throw 'Unexpected certificate boundary' }
    for ($i=$a.Length; $i -lt $offset; $i++) { if ($b[$i] -ne 0) { throw 'Unexpected padding' } }
    [Array]::Copy($a,$opt+64,$b,$opt+64,4)
    [Array]::Copy($a,$cert,$b,$cert,8)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $x = [Convert]::ToHexString($sha.ComputeHash($a))
        $y = [Convert]::ToHexString($sha.ComputeHash($b,0,$a.Length))
        if ($x -cne $y) { throw 'Signing response changed program bytes' }
    } finally { $sha.Dispose() }
}
function Confirm-Return([string]$before, [string]$after, [string[]]$allowed) {
    Assert-Files $before $allowed
    Assert-Files $after $allowed
    foreach ($k in $allowed) {
        $path = Join-Path $after $k
        Confirm-Signature $path
        Assert-SameProgram (Join-Path $before $k) $path
    }
}
function New-Installer {
    Confirm-Return $payload $returned $names
    $native = Get-NativePath
    Copy-Item -LiteralPath (Join-Path $returned 'NativeUninstaller.exe') -Destination $native -Force
    foreach ($k in $programs.Keys) {
        $rel = $programs[$k]
        $dest = Join-Path $tree $rel
        Copy-Item -LiteralPath (Join-Path $returned $k) -Destination $dest -Force
        $entry = @($doc.files | Where-Object { $_.path -ceq $rel })
        if ($entry.Count -ne 1) { throw 'Missing manifest program' }
        $entry[0].sha256 = (Get-FileHash -LiteralPath $dest).Hash.ToLowerInvariant()
        $entry[0].bytes = (Get-Item -LiteralPath $dest).Length
    }
    $doc | ConvertTo-Json -Depth 12 -Compress | Set-Content -LiteralPath $manifest -Encoding utf8NoBOM
    Invoke-Inno
    $exe = Join-Path $work "dist/$setupName"
    if ((Get-AuthenticodeSignature -LiteralPath $exe).Status -ne 'NotSigned') { throw 'Expected unsigned installer' }
    & $versions -Root $tree -Legacy (Join-Path $returned 'LegacyUninstall.exe') -NativeUninstaller $native -Setup $exe
    New-Item -ItemType Directory -Path $installer | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $installer 'Setup.exe')
    Assert-Files $installer @('Setup.exe')
}
function Get-Receipt {
    Confirm-Return $payload $returned $names
    Confirm-Return $installer $completed @('Setup.exe')
    $setup = Join-Path $completed 'Setup.exe'
    $prior = Join-Path $returned 'LegacyUninstall.exe'
    & $versions -Root $tree -Legacy $prior -NativeUninstaller (Get-NativePath) -Setup $setup
    $receipts = [ordered]@{}
    foreach ($k in ($names + @('Setup.exe'))) {
        $src = if ($k -ceq 'Setup.exe') { $installer } else { $payload }
        $dst = if ($k -ceq 'Setup.exe') { $completed } else { $returned }
        $receipts[$k] = [ordered]@{
            unsigned = (Get-FileHash -LiteralPath (Join-Path $src $k)).Hash.ToLowerInvariant()
            signed = (Get-FileHash -LiteralPath (Join-Path $dst $k)).Hash.ToLowerInvariant()
        }
    }
    $report = [ordered]@{
        schema=1
        commit=$env:GITHUB_SHA
        run=$env:GITHUB_RUN_ID
        version=$version
        windows_file_version=$fileVersion
        rehearsal=$rehearsal
        trusted=(-not $rehearsal)
        timestamp_required=(-not $rehearsal)
        signer=$(if ($rehearsal) { 'disposable-untrusted' } else { 'signpath-foundation' })
        digest='SHA256'
        setup=$receipts['Setup.exe'].signed
        legacy=$receipts['LegacyUninstall.exe'].signed
        files=$receipts
    }
    if ($rehearsal) { return $report }
    if (-not $env:PAYLOAD_REQUEST -or -not $env:INSTALLER_REQUEST -or $env:PAYLOAD_REQUEST -eq $env:INSTALLER_REQUEST) {
        throw 'Expected two independent signing requests'
    }
    # Keep service identifiers out of the downloadable evidence.
    $report['distinct_requests'] = 2
    $dest = Join-Path $env:RUNNER_TEMP 'signed'
    foreach ($child in @('product','dist','legacy')) {
        New-Item -ItemType Directory -Path (Join-Path $dest $child) | Out-Null
    }
    Copy-Item -LiteralPath $setup -Destination (Join-Path $dest "dist/$setupName")
    Copy-Item -LiteralPath $prior -Destination (Join-Path $dest 'legacy/Uninstall.exe')
    Copy-Item -LiteralPath $manifest -Destination (Join-Path $dest 'product')
    $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'signing.json') -Encoding utf8NoBOM
}
function New-TestResponse([string]$from, [string]$to) {
    New-Item -ItemType Directory -Path $to | Out-Null
    foreach ($f in Get-ChildItem -LiteralPath $from -File) {
        $p = Join-Path $to $f.Name
        Copy-Item -LiteralPath $f.FullName -Destination $p
        & $tool sign /fd SHA256 /s My /sha1 $fixture.Thumbprint $p
        if ($LASTEXITCODE -ne 0) { throw 'Test signing failed' }
    }
}
function Assert-Rejected([scriptblock]$action,[string]$why) {
    try { & $action } catch {
        if ($_.Exception.Message -notlike $why) { throw }
        return
    }
    throw "Invalid input accepted ($why)"
}
function Invoke-Rehearsal {
    Assert-Rejected { Confirm-ServiceSettings } 'Requires a new version*'
    Assert-Rejected { Assert-Template 'payload' (@($programs.Keys) + @('*.exe','NativeUninstaller.exe')) } 'Signing template must require*'
    New-Payload
    New-TestResponse $payload $returned
    Assert-Rejected { Assert-Files $payload ($names + @('runtime.dll')) } 'Unexpected artifact count'
    Assert-Rejected { Assert-Files $payload (@($programs.Keys) + @('runtime.dll','NativeUninstaller.exe')) } 'Unexpected artifact member'
    Assert-Rejected { Assert-SameProgram (Join-Path $payload 'Restore.exe') (Join-Path $returned 'Picker.exe') } '*'
    $bad = Join-Path $work 'altered.exe'
    $data = [IO.File]::ReadAllBytes((Join-Path $returned 'Uninstall.exe'))
    $data[64] = $data[64] -bxor 1
    [IO.File]::WriteAllBytes($bad,$data)
    Assert-Rejected { Assert-SameProgram (Join-Path $payload 'Uninstall.exe') $bad } 'Signing response changed program bytes'
    if ((Get-AuthenticodeSignature -LiteralPath $bad).Status -ne 'HashMismatch') { throw 'Expected damaged signature' }
    New-Installer
    New-TestResponse $installer $completed
    $report = Get-Receipt
    $install = Join-Path $env:LOCALAPPDATA "Programs/FishToxicology/$version"
    if (Test-Path -LiteralPath $install) { throw 'Unexpected existing install' }
    $argsSilent = @('/VERYSILENT','/SUPPRESSMSGBOXES','/SP-','/NORESTART')
    $process = Start-Process -FilePath (Join-Path $completed 'Setup.exe') -WindowStyle Hidden -ArgumentList $argsSilent -PassThru -Wait
    if ($process.ExitCode -ne 0) { throw "Test installation failed $($process.ExitCode)" }
    if ((Get-FileHash -LiteralPath (Join-Path $install 'distribution.json')).Hash -cne (Get-FileHash -LiteralPath $manifest).Hash) {
        throw 'Unexpected installed manifest'
    }
    foreach ($entry in $doc.files) {
        if ((Get-FileHash -LiteralPath (Join-Path $install $entry.path)).Hash -ne $entry.sha256) { throw 'Installed payload differs' }
    }
    foreach ($rel in $programs.Values) { Confirm-Signature (Join-Path $install $rel) }
    $uninstall = Join-Path $install 'maintenance/unins000.exe'
    Confirm-Signature $uninstall
    & $versions -Root $install -Legacy (Join-Path $returned 'LegacyUninstall.exe') -NativeUninstaller $uninstall -Setup (Join-Path $completed 'Setup.exe')
    $process = Start-Process -FilePath $uninstall -WindowStyle Hidden -ArgumentList $argsSilent -PassThru -Wait
    if ($process.ExitCode -ne 0 -or (Test-Path -LiteralPath (Join-Path $install 'FishToxicology.exe'))) { throw 'Test uninstall failed' }
    $report['installed_uninstaller_checked'] = $true
    $report['tampering_detected'] = $true
    $report['untrusted_rejected'] = $true
    $report['service_contacted'] = $false
    $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'signpath-rehearsal.json') -Encoding utf8NoBOM
    Write-Host 'SIGNPATH_REHEARSAL_PASS 6 payload files + Setup, negative cases, installed and removed. No SignPath access or trusted certificate.'
}
switch ($Stage) {
    'Prepare' { New-Payload }
    'Pack' { New-Installer }
    'Collect' { Get-Receipt }
    'Rehearse' {
        try {
            $fixture = New-SelfSignedCertificate -Type CodeSigningCert -Subject $subject -KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -KeyExportPolicy NonExportable -NotAfter (Get-Date).AddHours(2) -CertStoreLocation 'Cert:\CurrentUser\My'
            Invoke-Rehearsal
        } finally {
            if ($fixture -and $fixture.Thumbprint -cmatch '^[0-9A-F]{40}$' -and $fixture.Subject -ceq $subject) {
                Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($fixture.Thumbprint)" -DeleteKey -Force
            }
        }
    }
}
