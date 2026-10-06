param(
    [string]$Python = 'python',
    [string]$Clang = 'clang',
    [string]$SelfHostedCompiler,
    [switch]$SkipEmit,
    [switch]$RunSmoke
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$source = Join-Path $PSScriptRoot 'main.mn'
$hostSource = Join-Path $PSScriptRoot 'host_win32.c'
$runtimeSource = Join-Path $root 'runtime\native\mapanare_core.c'
$runtimeIncludes = Join-Path $root 'runtime\native'
$buildDir = Join-Path $root 'build'
$ir = Join-Path $buildDir 'desktop-calculator.ll'
$exe = Join-Path $buildDir 'desktop-calculator.exe'
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null

Push-Location $root
try {
    if (-not $SkipEmit) {
        if ($SelfHostedCompiler) {
            if (-not (Test-Path -LiteralPath $SelfHostedCompiler)) {
                throw "Self-hosted compiler is missing: $SelfHostedCompiler"
            }
            & $SelfHostedCompiler emit-llvm $source -o $ir
        } else {
            & $Python -m mapanare emit-llvm $source --target x86_64-windows-gnu -o $ir
        }
        if ($LASTEXITCODE -ne 0) { throw "Mapanare IR emission failed: $LASTEXITCODE" }
    }
    if (-not (Test-Path -LiteralPath $ir)) { throw "Generated IR is missing: $ir" }

    & $Clang -O2 -mwindows -I $runtimeIncludes $ir $hostSource $runtimeSource `
        -o $exe -luser32 -lws2_32 -lbcrypt -lm
    if ($LASTEXITCODE -ne 0) { throw "Windows linking failed: $LASTEXITCODE" }

    if ($RunSmoke) {
        & (Join-Path $PSScriptRoot 'smoke.ps1') -Executable $exe
        if ($LASTEXITCODE -ne 0) { throw "GUI smoke failed: $LASTEXITCODE" }
    }
    Write-Output $exe
} finally {
    Pop-Location
}
