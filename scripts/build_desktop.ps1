param(
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$Python = 'python',
    [string]$Clang = 'clang',
    [string]$SelfHostedCompiler,
    [switch]$SkipEmit
)

$ErrorActionPreference = 'Stop'
if ($Name -notmatch '^[a-z][a-z0-9-]*$') {
    throw 'Name must contain lowercase letters, digits, and hyphens, starting with a letter'
}
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$sourcePath = (Resolve-Path -LiteralPath $Source).Path
$compilerPath = if ($SelfHostedCompiler) { (Resolve-Path -LiteralPath $SelfHostedCompiler).Path } else { $null }
$hostSource = Join-Path $root 'runtime\desktop\host_win32.c'
$runtimeSource = Join-Path $root 'runtime\native\mapanare_core.c'
$runtimeIncludes = Join-Path $root 'runtime\native'
$buildDir = Join-Path $root 'build'
$ir = Join-Path $buildDir "$Name.ll"
$exe = Join-Path $buildDir "$Name.exe"
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null

Push-Location $root
try {
    if (-not $SkipEmit) {
        if ($compilerPath) {
            & $compilerPath emit-llvm $sourcePath -o $ir | Out-Host
        } else {
            & $Python -m mapanare emit-llvm $sourcePath --target x86_64-windows-gnu -o $ir | Out-Host
        }
        if ($LASTEXITCODE -ne 0) { throw "Mapanare IR emission failed: $LASTEXITCODE" }
    }
    if (-not (Test-Path -LiteralPath $ir)) { throw "Generated IR is missing: $ir" }

    & $Clang -O2 -mwindows -I $runtimeIncludes $ir $hostSource $runtimeSource `
        -o $exe -luser32 -lws2_32 -lbcrypt -lm
    if ($LASTEXITCODE -ne 0) { throw "Windows linking failed: $LASTEXITCODE" }
    Write-Output $exe
} finally {
    Pop-Location
}
