# No external path or executable input. Only an artifact produced by the tested job of this run.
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
$root = Join-Path $env:LOCALAPPDATA "Programs/FishToxicology/$version"
if (Test-Path -LiteralPath $root) { throw 'The host already contains this build' }
$process = Start-Process -FilePath $path -WindowStyle Hidden -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/SP-','/NORESTART') -Wait -PassThru
if ($process.ExitCode -ne 0) { throw "Installation failed ($($process.ExitCode))" }
$manifest = Get-Content -LiteralPath (Join-Path $root 'distribution.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($manifest.commit -ne $env:GITHUB_SHA -or $manifest.version -ne $version -or $manifest.private_materials -ne $false) {
    throw 'Installed product does not match this run'
}
$reader = Join-Path $root 'software/app/software/runtime/python/python.exe'
if (-not (Test-Path -LiteralPath $reader -PathType Leaf)) { throw 'Missing embedded reader' }
"READER=$reader" | Out-File -LiteralPath $env:GITHUB_ENV -Append -Encoding utf8
Write-Host "INSTALLED $version $env:VERIFIED_EXE"
