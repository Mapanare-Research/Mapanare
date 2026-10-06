param(
    [string]$Python = 'python',
    [string]$Clang = 'clang',
    [string]$SelfHostedCompiler,
    [switch]$SkipEmit,
    [switch]$RunSmoke
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$builder = Join-Path $root 'scripts\build_desktop.ps1'
$source = Join-Path $PSScriptRoot 'main.mn'
$exe = & $builder -Source $source -Name 'desktop-calculator' -Python $Python `
    -Clang $Clang -SelfHostedCompiler $SelfHostedCompiler -SkipEmit:$SkipEmit
if ($RunSmoke) {
    & (Join-Path $PSScriptRoot 'smoke.ps1') -Executable $exe
    if ($LASTEXITCODE -ne 0) { throw "GUI smoke failed: $LASTEXITCODE" }
}
Write-Output $exe
