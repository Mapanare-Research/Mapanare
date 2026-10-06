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
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern bool PostMessage(IntPtr window, uint message, IntPtr wparam, IntPtr lparam);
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

    function Press-Character([char]$character) {
        if (-not [CalculatorWindow]::PostMessage($window, 0x0102, [IntPtr][int]$character, [IntPtr]::Zero)) {
            throw "Could not post '$character'"
        }
        Start-Sleep -Milliseconds 30
    }

    function Press-Key([int]$key) {
        if (-not [CalculatorWindow]::PostMessage($window, 0x0100, [IntPtr]$key, [IntPtr]::Zero)) {
            throw "Could not post key $key"
        }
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
    Press-Character 'c'
    Press-Character '1'
    Press-Character '2'
    Press-Character '3'
    if ((Read-Display) -ne '123') { throw 'Keyboard digits failed' }
    Press-Key 8
    if ((Read-Display) -ne '12') { throw 'Keyboard backspace failed' }
    Press-Character '+'
    Press-Character '8'
    Press-Key 13
    if ((Read-Display) -ne '20') { throw 'Keyboard calculation failed' }
    Press-Key 27
    if ((Read-Display) -ne '0') { throw 'Escape clear failed' }
    Press-Key 55
    if ((Read-Display) -ne '7') { throw 'Virtual-key digit translation failed' }
    Press-Character 'c'
    Press-Character '9'
    Press-Character '8'
    Press-Button 16
    if ((Read-Display) -ne '9') { throw 'Back button failed' }
    [void][CalculatorWindow]::SendMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    if (-not $process.WaitForExit(3000)) { throw 'Calculator did not exit after close' }
    if ($process.ExitCode -ne 0) { throw "Calculator exited with code $($process.ExitCode)" }
    Write-Output 'Desktop calculator smoke: PASS'
} finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
}
