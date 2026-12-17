# Read the native resources from the actual files, without launching any EXE.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Root,
    [string] $Setup,
    [string] $Legacy,
    [string] $NativeUninstaller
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
$paths = @()
foreach ($extra in @($Setup, $Legacy, $NativeUninstaller)) {
    if ($extra) { $paths += $extra }
}
if (-not $Setup -and -not ($Legacy -and $NativeUninstaller)) { throw 'Expected a Setup or a complete signing payload' }
foreach ($name in @('FishToxicology.exe','Restore.exe','Uninstall.exe','software/app/Picker.exe')) {
    $paths += Join-Path $Root $name
}
foreach ($path in $paths) {
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($path)
    $native = @($info.FileMajorPart, $info.FileMinorPart, $info.FileBuildPart, $info.FilePrivatePart) -join '.'
    # Inno pads text resources with spaces. Only its two executables can use this exception.
    $product = $info.ProductVersion
    $name = $info.ProductName
    if ($path -ceq $Setup -or $path -ceq $NativeUninstaller) {
        $product = $product.TrimEnd([char]32)
        $name = $name.TrimEnd([char]32)
    }
    # Inno reserves its uninstaller file version for internal compatibility.
    # Its product resources still identify this particular desktop release.
    $binaryProduct = @($info.ProductMajorPart, $info.ProductMinorPart, $info.ProductBuildPart, $info.ProductPrivatePart) -join '.'
    $numericOK = if ($path -ceq $NativeUninstaller) {
        Write-Host "INNO_UNINSTALLER file=$native product=$binaryProduct display=$product"
        $info.FileMajorPart -gt 0 -and $binaryProduct -ceq $expected
    } else {
        $native -ceq $expected
    }
    if (-not $numericOK -or $product -cne $manifest.version -or $name -cne 'FishToxicology Desktop') {
        throw "Product mismatch on $($info.FileName) ($native, $binaryProduct, $product, $name)"
    }
}
Write-Host "VERSION_READBACK $($manifest.version) / $expected across $($paths.Count) Windows executables"
