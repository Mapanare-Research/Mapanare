param(
    [Parameter(Mandatory = $true)]
    [string]$Executable
)

$ErrorActionPreference = 'Stop'
$binary = (Resolve-Path -LiteralPath $Executable).Path

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class CalculatorWindow {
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
        $window = [CalculatorWindow]::FindWindow('MapanareDesktopWindow', 'Mapanare Calculator')
        if ($window -ne [IntPtr]::Zero) { break }
        if ($process.HasExited) { throw "Calculator exited with code $($process.ExitCode)" }
        Start-Sleep -Milliseconds 100
    }
    if ($window -eq [IntPtr]::Zero) { throw 'Calculator window did not appear' }
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        if ([CalculatorWindow]::GetDlgItem($window, 100) -ne [IntPtr]::Zero) { break }
        Start-Sleep -Milliseconds 100
    }

    function Read-Display {
        $display = [CalculatorWindow]::GetDlgItem($window, 100)
        if ($display -eq [IntPtr]::Zero) { throw 'Calculator display is missing' }
        $buffer = [System.Text.StringBuilder]::new(128)
        [void][CalculatorWindow]::GetWindowText($display, $buffer, $buffer.Capacity)
        return $buffer.ToString()
    }

    function Press-Button([int]$id) {
        $button = [CalculatorWindow]::GetDlgItem($window, $id)
        if ($button -eq [IntPtr]::Zero) { throw "Button $id is missing" }
        [void][CalculatorWindow]::SendMessage($window, 0x0111, [IntPtr]$id, $button)
        Start-Sleep -Milliseconds 30
    }

    if ((Read-Display) -ne '0') { throw 'Initial display is wrong' }
    Press-Button 7
    if ((Read-Display) -ne '7') { throw 'Digit input did not update the display' }
    Press-Button 10
    Press-Button 8
    Press-Button 14
    if ((Read-Display) -ne '15') { throw "7 + 8 gave '$(Read-Display)'" }
    Press-Button 15
    if ((Read-Display) -ne '0') { throw 'Clear did not reset the display' }
    Press-Button 8
    Press-Button 13
    Press-Button 0
    Press-Button 14
    if ((Read-Display) -ne 'Cannot divide by zero') {
        throw "Division by zero gave '$(Read-Display)'"
    }
    [void][CalculatorWindow]::SendMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    if (-not $process.WaitForExit(3000)) { throw 'Calculator did not exit after close' }
    if ($process.ExitCode -ne 0) { throw "Calculator exited with code $($process.ExitCode)" }
    Write-Output 'Desktop calculator smoke: PASS'
} finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
}
