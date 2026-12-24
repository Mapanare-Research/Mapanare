param(
    [Parameter(Mandatory = $true)][string]$Executable,
    [ValidateRange(1, 100)][int]$Cycles = 100
)

$ErrorActionPreference = 'Stop'
$binary = (Resolve-Path -LiteralPath $Executable).Path

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class LifecycleWindow {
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
    $baseline = $null
    for ($cycle = 0; $cycle -lt $Cycles; $cycle++) {
        $window = [IntPtr]::Zero
        for ($attempt = 0; $attempt -lt 500; $attempt++) {
            $candidate = [LifecycleWindow]::FindWindow('MapanareDesktopWindow', 'Mapanare Lifecycle')
            if ($candidate -ne [IntPtr]::Zero) {
                $label = [LifecycleWindow]::GetDlgItem($candidate, 100)
                if ($label -ne [IntPtr]::Zero) {
                    $buffer = [System.Text.StringBuilder]::new(32)
                    [void][LifecycleWindow]::GetWindowText($label, $buffer, $buffer.Capacity)
                    if ($buffer.ToString() -eq [string]$cycle) {
                        $window = $candidate
                        break
                    }
                }
            }
            if ($process.HasExited) { throw "Lifecycle app exited at cycle $cycle with code $($process.ExitCode)" }
            Start-Sleep -Milliseconds 10
        }
        if ($window -eq [IntPtr]::Zero) { throw "Window $cycle did not appear" }
        $process.Refresh()
        if ($cycle -eq 5) {
            $baseline = [PSCustomObject]@{
                PrivateBytes = $process.PrivateMemorySize64
                Handles = $process.HandleCount
            }
        }
        if ($cycle -eq $Cycles - 1 -and $baseline) {
            $memoryGrowth = $process.PrivateMemorySize64 - $baseline.PrivateBytes
            $handleGrowth = $process.HandleCount - $baseline.Handles
            if ($memoryGrowth -gt 1MB) { throw "Private memory grew by $memoryGrowth bytes" }
            if ($handleGrowth -gt 4) { throw "Handle count grew by $handleGrowth" }
            Write-Output "Lifecycle memory growth: $memoryGrowth bytes; handle growth: $handleGrowth"
        }
        [void][LifecycleWindow]::SendMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    }
    if ($Cycles -eq 100) {
        if (-not $process.WaitForExit(3000)) { throw 'Lifecycle app did not exit' }
        if ($process.ExitCode -ne 0) { throw "Lifecycle app exited with code $($process.ExitCode)" }
    }
    Write-Output "Desktop lifecycle: PASS ($Cycles windows)"
} finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
}
