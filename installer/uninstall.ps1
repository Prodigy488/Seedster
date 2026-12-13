# WireLime uninstaller.  Your downloads and your settings (%APPDATA%\WireLime) are left in place.
param([switch]$Quiet)
$ErrorActionPreference = 'Continue'
$dest = $PSScriptRoot

if ((Split-Path $dest -Leaf) -ne 'WireLime') { exit 1 }
if (-not $Quiet) {
    Add-Type -AssemblyName PresentationFramework
    $r = [System.Windows.MessageBox]::Show("Remove WireLime from this computer?`n`nYour downloaded files and settings are kept.", 'Uninstall WireLime', 'YesNo')
    if ($r -ne 'Yes') { exit 0 }
}

Get-Process WireLime -ErrorAction SilentlyContinue | ForEach-Object { [void]$_.CloseMainWindow() }
Start-Sleep -Seconds 2
Get-Process WireLime -ErrorAction SilentlyContinue | Stop-Process -Force

foreach ($l in @((Join-Path ([Environment]::GetFolderPath('Programs')) 'WireLime.lnk'),
                 (Join-Path ([Environment]::GetFolderPath('Desktop')) 'WireLime.lnk'))) {
    Remove-Item $l -Force -ErrorAction SilentlyContinue
}
$cls = 'HKCU:\Software\Classes'
Remove-Item "$cls\WireLime.Torrent", "$cls\WireLime.Magnet", 'HKCU:\Software\WireLime',
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WireLime' -Recurse -Force -ErrorAction SilentlyContinue
Remove-ItemProperty "$cls\.torrent\OpenWithProgids" -Name 'WireLime.Torrent' -ErrorAction SilentlyContinue
Remove-ItemProperty 'HKCU:\Software\RegisteredApplications' -Name 'WireLime' -ErrorAction SilentlyContinue

# This script lives inside the folder being removed, so delete it from a detached helper.
Start-Process cmd.exe -ArgumentList "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$dest`"" -WindowStyle Hidden
if (-not $Quiet) { [void][System.Windows.MessageBox]::Show('WireLime has been removed.', 'Uninstall WireLime') }
