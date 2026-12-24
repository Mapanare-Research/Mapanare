param(
    [Parameter(Mandatory = $true)]
    [string]$Executable,
    [ValidateRange(1000, 100000)]
    [int]$Cycles = 50000
)

$ErrorActionPreference = 'Stop'
$binary = (Resolve-Path -LiteralPath $Executable).Path

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class CalculatorStressWindow {
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr FindWindow(string className, string windowName);
    [DllImport("user32.dll")]
    public static extern IntPtr GetDlgItem(IntPtr parent, int id);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowText(IntPtr window, StringBuilder text, int capacity);
    [DllImport("user32.dll")]
    public static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr wparam, IntPtr lparam);
}
"@

$process = Start-Process -FilePath $binary -PassThru -WindowStyle Hidden
try {
    $window = [IntPtr]::Zero
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        $window = [CalculatorStressWindow]::FindWindow('MapanareDesktopWindow', 'Mapanare Calculator')
        if ($window -ne [IntPtr]::Zero) { break }
        if ($process.HasExited) { throw "Calculator exited with code $($process.ExitCode)" }
        Start-Sleep -Milliseconds 100
    }
    if ($window -eq [IntPtr]::Zero) { throw 'Calculator window did not appear' }
    $display = [IntPtr]::Zero
    $clear = [IntPtr]::Zero
    $seven = [IntPtr]::Zero
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        $display = [CalculatorStressWindow]::GetDlgItem($window, 100)
        $clear = [CalculatorStressWindow]::GetDlgItem($window, 15)
        $seven = [CalculatorStressWindow]::GetDlgItem($window, 7)
        if ($display -ne [IntPtr]::Zero -and $clear -ne [IntPtr]::Zero -and $seven -ne [IntPtr]::Zero) {
            break
        }
        Start-Sleep -Milliseconds 100
    }
    if ($display -eq [IntPtr]::Zero -or $clear -eq [IntPtr]::Zero -or $seven -eq [IntPtr]::Zero) {
        throw 'Calculator controls are missing'
    }

    function Wait-Display([string]$expected) {
        for ($attempt = 0; $attempt -lt 500; $attempt++) {
            $buffer = [System.Text.StringBuilder]::new(128)
            [void][CalculatorStressWindow]::GetWindowText($display, $buffer, $buffer.Capacity)
            if ($buffer.ToString() -eq $expected) { return }
            if ($process.HasExited) { throw "Calculator exited with code $($process.ExitCode)" }
            Start-Sleep -Milliseconds 2
        }
        throw "Display did not become '$expected'"
    }

    Wait-Display '0'
    $baseline = $null
    for ($cycle = 1; $cycle -le $Cycles; $cycle++) {
        [void][CalculatorStressWindow]::SendMessage($window, 0x0111, [IntPtr]15, $clear)
        Wait-Display '0'
        [void][CalculatorStressWindow]::SendMessage($window, 0x0111, [IntPtr]7, $seven)
        Wait-Display '7'

        if ($cycle -eq 500 -or $cycle % 5000 -eq 0 -or $cycle -eq $Cycles) {
            $process.Refresh()
            $sample = [PSCustomObject]@{
                Cycle = $cycle
                PrivateBytes = $process.PrivateMemorySize64
                Handles = $process.HandleCount
            }
            if ($cycle -eq 500) { $baseline = $sample }
            Write-Output $sample
            if ($cycle -eq $Cycles) {
                $privateGrowth = $sample.PrivateBytes - $baseline.PrivateBytes
                $handleGrowth = $sample.Handles - $baseline.Handles
                if ($privateGrowth -gt 1MB) {
                    throw "Private memory grew by $privateGrowth bytes after warm-up"
                }
                if ($handleGrowth -gt 4) {
                    throw "Handle count grew by $handleGrowth after warm-up"
                }
            }
        }
    }
    [void][CalculatorStressWindow]::SendMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    if (-not $process.WaitForExit(3000)) { throw 'Calculator did not exit after close' }
    if ($process.ExitCode -ne 0) { throw "Calculator exited with code $($process.ExitCode)" }
    Write-Output "Desktop calculator stress: PASS ($($Cycles * 2) state changes)"
} finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
}
