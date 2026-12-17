# Only the same-run candidate, or the separately pinned public installer checked below.
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows' -or
    $env:FISH_ISOLATED_LIBRARY_QA -ne '1' -or $env:GITHUB_ACTIONS -ne 'true') {
    throw 'Disposable GitHub-hosted Windows job required'
}
$setup = @(Get-ChildItem -LiteralPath (Join-Path $env:RUNNER_TEMP 'candidate') -Filter '*.exe' -File)
if ($setup.Count -ne 1 -or $setup[0].Name -notmatch '^FishToxicology-Setup-(\d+\.\d+\.\d+(?:-rc\.\d+)?)-x64\.exe$') {
    throw 'Unexpected distribution'
}
$version = $Matches[1]
$path = $setup[0].FullName
if ($env:VERIFIED_EXE -notmatch '^[a-fA-F0-9]{64}$' -or
    (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $env:VERIFIED_EXE) {
    throw 'Missing or incorrect tested installer digest'
}
$expectedCommit = $env:GITHUB_SHA
if ($env:PUBLISHED_SOURCE) {
    if ($env:GITHUB_REPOSITORY -cne 'Accsy7/fish-toxicology-research' -or
        $env:GITHUB_WORKFLOW_REF -cne "Accsy7/fish-toxicology-research/.github/workflows/portable.yml@$env:GITHUB_REF" -or
        $env:GITHUB_REF -notin @('refs/heads/main', 'refs/heads/fix/portable-v2') -or
        $env:GITHUB_EVENT_NAME -notin @('push', 'workflow_dispatch') -or $env:FISH_PUBLISHED_ACCEPTANCE -or
        $env:FISH_SCALE -cne 'full' -or $version -cne '2.0.0-rc.10' -or
        $env:PUBLISHED_SOURCE -cne '6b268e257efb0a36264d9996c41d57707799ccb0' -or
        $env:VERIFIED_EXE -cne '0367ad2a2bc22f0ee46fff280fd30a7f435e0163de26efb2261b7e6656977f65' -or
        $env:VERIFIED_MANIFEST -cne '6055f63551f6c13356e4ecc7deeef0fa95dbdc0f2f873c7f1ddceffe266732ea') {
        throw 'Unrecognised released installer or source for the two-host handoff'
    }
    $expectedCommit = $env:PUBLISHED_SOURCE
}
if ($env:FISH_PUBLISHED_ACCEPTANCE -eq '1') {
    if ($env:GITHUB_REPOSITORY -ne 'Accsy7/fish-toxicology-research' -or
        $env:GITHUB_WORKFLOW_REF -ne "Accsy7/fish-toxicology-research/.github/workflows/published.yml@$env:GITHUB_REF" -or
        $env:GITHUB_REF -notin @('refs/heads/main', 'refs/heads/fix/portable-v2') -or
        $version -ne '2.0.0-rc.9' -or $env:VERIFIED_EXE -ne 'c66f346b8929b42ea2307361025a617e446c9c2e588cf6740223b57d7f92b253') {
        throw 'Unexpected public acceptance request'
    }
    $expectedCommit = '050c5c2d2ea6a3cf11e55912e49316f9a56a3207'
}
$root = Join-Path $env:LOCALAPPDATA "Programs/FishToxicology/$version"
if (Test-Path -LiteralPath $root) { throw 'The host already contains this build' }
$process = Start-Process -FilePath $path -WindowStyle Hidden -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/SP-','/NORESTART') -Wait -PassThru
if ($process.ExitCode -ne 0) { throw "Installation failed ($($process.ExitCode))" }
$list = Join-Path $root 'distribution.json'
$distribution = (Get-FileHash -LiteralPath $list -Algorithm SHA256).Hash.ToLowerInvariant()
if ($env:FISH_PUBLISHED_ACCEPTANCE -ne '1' -and
    ($env:VERIFIED_MANIFEST -notmatch '^[a-fA-F0-9]{64}$' -or $distribution -ne $env:VERIFIED_MANIFEST)) {
    throw 'Installed distribution manifest differs from the originally tested installation'
}
$manifest = Get-Content -LiteralPath $list -Raw -Encoding UTF8 | ConvertFrom-Json
if ($manifest.commit -ne $expectedCommit -or $manifest.version -ne $version -or $manifest.private_materials -ne $false) {
    throw 'Installed product does not match this run'
}
$seen = @{}
foreach ($entry in $manifest.files) {
    $name = $entry.path
    if (-not $name -or $name -match '(^|/)\.\.?(/|$)|[:\\]|^/' -or $seen.ContainsKey($name)) {
        throw 'Invalid or duplicate installed file entry'
    }
    $program = Get-Item -LiteralPath (Join-Path $root $name) -Force
    if ($program.PSIsContainer -or ($program.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $program.Length -ne $entry.bytes -or
        (Get-FileHash -LiteralPath $program.FullName -Algorithm SHA256).Hash -ne $entry.sha256) {
        throw 'Installed payload differs from its release inventory'
    }
    $seen[$name] = $true
}
foreach ($required in @('FishToxicology.exe','Restore.exe','Uninstall.exe','software/app/Picker.exe',
                         'software/app/software/runtime/python/python.exe')) {
    if (-not $seen.ContainsKey($required)) { throw 'Incomplete installed application' }
}
Write-Host "INSTALLED_PAYLOAD $($seen.Count) files $distribution"
$reader = Join-Path $root 'software/app/software/runtime/python/python.exe'
if (-not (Test-Path -LiteralPath $reader -PathType Leaf)) { throw 'Missing embedded reader' }
"READER=$reader" | Out-File -LiteralPath $env:GITHUB_ENV -Append -Encoding utf8
Write-Host "INSTALLED $version $env:VERIFIED_EXE"
