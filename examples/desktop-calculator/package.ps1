param([string]$Version = '0.1.0')

$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') {
    throw 'Version must have the form 0.1.0'
}

$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$buildDir = Join-Path $root 'build'
$exe = Join-Path $buildDir 'desktop-calculator.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw "Build the calculator first: $exe" }

$bundleName = "mapanare-calculator-$Version-win-x64"
$staging = Join-Path $buildDir $bundleName
New-Item -ItemType Directory -Force -Path $staging | Out-Null
Copy-Item -LiteralPath $exe -Destination (Join-Path $staging 'desktop-calculator.exe') -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'PREVIEW.txt') `
    -Destination (Join-Path $staging 'README.txt') -Force

$zip = Join-Path $buildDir "$bundleName.zip"
Compress-Archive -LiteralPath (Join-Path $staging 'desktop-calculator.exe'), `
    (Join-Path $staging 'README.txt') -DestinationPath $zip -Force
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
Write-Output "Bundle: $zip"
Write-Output "SHA256: $hash"
