param([Parameter(Mandatory = $true)][string]$Executable)

$ErrorActionPreference = 'Stop'
$binary = (Resolve-Path -LiteralPath $Executable).Path

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class CounterWindow {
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
        $window = [CounterWindow]::FindWindow('MapanareDesktopWindow', 'Mapanare Counter')
        if ($window -ne [IntPtr]::Zero) { break }
        if ($process.HasExited) { throw "Counter exited with code $($process.ExitCode)" }
        Start-Sleep -Milliseconds 100
    }
    if ($window -eq [IntPtr]::Zero) { throw 'Counter window did not appear' }
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        if ([CounterWindow]::GetDlgItem($window, 100) -ne [IntPtr]::Zero) { break }
        Start-Sleep -Milliseconds 100
    }

    function Read-Display {
        $display = [CounterWindow]::GetDlgItem($window, 100)
        if ($display -eq [IntPtr]::Zero) { throw 'Counter display is missing' }
        $buffer = [System.Text.StringBuilder]::new(128)
        [void][CounterWindow]::GetWindowText($display, $buffer, $buffer.Capacity)
        return $buffer.ToString()
    }

    function Press-Button([int]$id) {
        $button = [CounterWindow]::GetDlgItem($window, $id)
        if ($button -eq [IntPtr]::Zero) { throw "Button $id is missing" }
        [void][CounterWindow]::SendMessage($window, 0x0111, [IntPtr]$id, $button)
        Start-Sleep -Milliseconds 30
    }

    if ((Read-Display) -ne '0') { throw 'Initial display is wrong' }
    Press-Button 1
    Press-Button 1
    if ((Read-Display) -ne '2') { throw 'Increment failed' }
    Press-Button 2
    if ((Read-Display) -ne '1') { throw 'Decrement failed' }
    Press-Button 3
    if ((Read-Display) -ne '0') { throw 'Reset failed' }
    [void][CounterWindow]::SendMessage($window, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
    if (-not $process.WaitForExit(3000)) { throw 'Counter did not exit after close' }
    if ($process.ExitCode -ne 0) { throw "Counter exited with code $($process.ExitCode)" }
    Write-Output 'Desktop counter smoke: PASS'
} finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
}
