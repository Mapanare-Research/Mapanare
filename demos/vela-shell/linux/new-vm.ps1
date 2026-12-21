# Create a new, isolated VM. Use open-vm.ps1 for an already provisioned desk.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '../../..')
$name = 'vela-mapanare'
function Invoke-Multipass {
    & multipass @args
    if ($LASTEXITCODE -ne 0) { throw "Multipass failed during $($args[0])." }
}
$existing = (Invoke-Multipass list --format json | Out-String | ConvertFrom-Json).list
if ($existing.name -contains $name) { throw "$name already exists. Use open-vm.ps1 to open it." }
wsl bash demos/vela-shell/build.sh
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
$packages = 'build/vela-shell/vm-packages'
New-Item -ItemType Directory -Force $packages | Out-Null
function Get-PackageFile($repo, $tag, $file, $sha) {
    $dest = Join-Path $packages $file
    if (-not (Test-Path -LiteralPath $dest)) {
        gh release download $tag --repo $repo --pattern $file --dir $packages
        if ($LASTEXITCODE -ne 0) { throw "Could not download $file." }
    }
    if ((Get-FileHash -LiteralPath $dest).Hash -ine $sha) { throw "Release digest mismatch for $file." }
    $dest
}
$faro = Get-PackageFile 'jhd3197/Faro' 'v1.4.19' 'Faro_1.4.19_amd64.deb' 'd075f80787c58ae1219a5d75ce7380d0b14999a00a3836c0992fa85cd06803a2'
$photo = Get-PackageFile 'storytold/photocraft' 'v0.23.1' 'photocraft-0.23.1-linux-x86_64.deb' 'baabdcdbe46df2f72ccf6ecc2e98be00fbc33dbd4c1cd9426362a89a4b95f673'
Invoke-Multipass launch 24.04 --name $name --cpus 2 --memory 4G --disk 14G --timeout 420
$guest = '/home/ubuntu/vela-session'
Invoke-Multipass exec $name '--' mkdir -p $guest
Invoke-Multipass transfer $faro $photo build/vela-shell/libvela-desktop.so "$PSScriptRoot/session.py" "$PSScriptRoot/install-guest.sh" "$PSScriptRoot/start-session.sh" "$PSScriptRoot/check-session.py" "${name}:$guest/"
$kernel = (Invoke-Multipass exec $name '--' uname -r).Trim()
Invoke-Multipass exec $name '--' sudo apt-get update -qq
Invoke-Multipass exec $name --working-directory $guest '--' sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends lightdm lightdm-gtk-greeter xserver-xorg-core xserver-xorg-video-fbdev xserver-xorg-input-libinput x11-xserver-utils x11-apps xauth openbox wmctrl xdotool scrot python3-tk dbus-x11 mesa-vulkan-drivers libgl1-mesa-dri fonts-dejavu-core zenity at-spi2-core "linux-modules-extra-$kernel" ./Faro_1.4.19_amd64.deb ./photocraft-0.23.1-linux-x86_64.deb
Invoke-Multipass exec $name --working-directory $guest '--' sudo sh install-guest.sh
Invoke-Multipass stop $name
Set-VMVideo -VMName $name -HorizontalResolution 1920 -VerticalResolution 1080 -ResolutionType Single
Invoke-Multipass start $name --timeout 240
