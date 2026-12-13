# Builds WireLime-Setup.exe (a WinRAR self-extracting installer; needs WinRAR installed).
#   .\installer\build.ps1 -Python C:\wl-venv\Scripts\python.exe
# Use a SHORT -Out path: libtorrent's DLL fails to load from very long paths.
param(
    [string]$Python = 'C:\wl-venv\Scripts\python.exe',
    [string]$Out = 'C:\wl-build'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = (& $Python -c "import sys; sys.path.insert(0, r'$root'); import wirelime; print(wirelime.__version__)").Trim()
New-Item -ItemType Directory -Force $Out | Out-Null
$payload = Join-Path $Out 'payload'
New-Item -ItemType Directory -Force $payload | Out-Null

Write-Host "1/4 PyInstaller..."
Push-Location $root
& $Python -m PyInstaller --noconfirm --clean --windowed --name WireLime `
    --icon "$root\assets\wirelime.ico" --add-data "$root\assets;assets" `
    --distpath "$Out\dist" --workpath "$Out\work" --specpath $Out `
    --exclude-module tkinter --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick --exclude-module PySide6.Qt3DCore `
    main.py | Out-Null
Pop-Location
if (-not (Test-Path "$Out\dist\WireLime\WireLime.exe")) { throw 'PyInstaller build failed' }

Write-Host "2/4 Packing program files..."
$zip = Join-Path $payload 'WireLime-app.zip'
Remove-Item $zip -ErrorAction SilentlyContinue
& tar.exe -a -c -f $zip -C "$Out\dist\WireLime" .
Copy-Item "$PSScriptRoot\install.ps1", "$PSScriptRoot\uninstall.ps1", "$PSScriptRoot\install.cmd" $payload -Force
Set-Content "$payload\version.txt" $version -NoNewline

Write-Host "3/3 Building self-extracting installer (WinRAR)..."
$wr = 'C:\Program Files\WinRAR\Rar.exe'
if (-not (Test-Path $wr)) { throw 'WinRAR (Rar.exe) not found in C:\Program Files\WinRAR' }
$target = Join-Path $Out 'WireLime-Setup.exe'
Remove-Item $target -ErrorAction SilentlyContinue
$comment = Join-Path $Out 'sfx-comment.txt'
@"
Title=WireLime Setup
Text
{
Install WireLime $version for your user account?
}
Setup=powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File install.ps1
TempMode
Silent=1
Overwrite=1
"@ | Set-Content $comment -Encoding ASCII
Push-Location $payload
& $wr a -sfx -ep1 -m0 "-z$comment" $target install.cmd install.ps1 uninstall.ps1 version.txt WireLime-app.zip | Out-Null
Pop-Location
if (-not (Test-Path $target)) { throw 'WinRAR did not produce the installer' }
Write-Host ("Done: {0} ({1} MB)" -f $target, [math]::Round((Get-Item $target).Length / 1MB, 1))
