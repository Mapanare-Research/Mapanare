$ErrorActionPreference = 'Stop'
$name = 'vela-mapanare'
multipass start $name
if ($LASTEXITCODE -ne 0) { throw "Could not start $name." }
Start-Process -FilePath "$env:SystemRoot/System32/vmconnect.exe" -ArgumentList @('localhost', $name)
