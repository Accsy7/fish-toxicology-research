# Read the native resources from the actual files, without launching any EXE.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Root,
    [Parameter(Mandatory)][string] $Setup
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$manifest = Get-Content -LiteralPath (Join-Path $Root 'distribution.json') -Encoding UTF8 -Raw | ConvertFrom-Json
if ($manifest.version -cnotmatch '^(?<base>(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2})(?:-rc\.(?<rc>[1-9][0-9]{0,4}))?\z') {
    throw 'Malformed release number'
}
$base = $Matches['base']
$rc = $Matches['rc']
if (($rc -and [int]$rc -ge 65534) -or @($base.Split('.') | Where-Object { [int]$_ -gt 65534 }).Count) {
    throw 'Invalid or reserved release component'
}
$last = if ($rc) { $rc } else { '65534' }
$expected = "$base.$last"
if ($manifest.windows_file_version -cne $expected) { throw 'Manifest does not match Windows version policy' }
$paths = @($Setup)
foreach ($name in @('FishToxicology.exe','Restore.exe','Uninstall.exe','software/app/Picker.exe')) {
    $paths += Join-Path $Root $name
}
foreach ($path in $paths) {
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($path)
    $native = @($info.FileMajorPart, $info.FileMinorPart, $info.FileBuildPart, $info.FilePrivatePart) -join '.'
    # Inno pads the setup loader's text resource with trailing spaces.
    # Keep the full numeric comparison and compare all other strings exactly.
    $product = if ($path -ceq $Setup) { $info.ProductVersion.TrimEnd([char]32) } else { $info.ProductVersion }
    if ($native -cne $expected -or $product -cne $manifest.version) {
        throw "Version mismatch on $($info.FileName) ($native, $($info.ProductVersion))"
    }
}
Write-Host "VERSION_READBACK $($manifest.version) / $expected across $($paths.Count) Windows executables"
