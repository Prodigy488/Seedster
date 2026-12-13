# Seedster uninstaller.  Your downloads and your settings (%APPDATA%\Seedster) are left in place.
param([switch]$Quiet)
$ErrorActionPreference = 'Continue'
$dest = $PSScriptRoot

if ((Split-Path $dest -Leaf) -ne 'Seedster') { exit 1 }
if (-not $Quiet) {
    Add-Type -AssemblyName PresentationFramework
    $r = [System.Windows.MessageBox]::Show("Remove Seedster from this computer?`n`nYour downloaded files and settings are kept.", 'Uninstall Seedster', 'YesNo')
    if ($r -ne 'Yes') { exit 0 }
}

Get-Process Seedster -ErrorAction SilentlyContinue | ForEach-Object { [void]$_.CloseMainWindow() }
Start-Sleep -Seconds 2
Get-Process Seedster -ErrorAction SilentlyContinue | Stop-Process -Force

foreach ($l in @((Join-Path ([Environment]::GetFolderPath('Programs')) 'Seedster.lnk'),
                 (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Seedster.lnk'))) {
    Remove-Item $l -Force -ErrorAction SilentlyContinue
}
$cls = 'HKCU:\Software\Classes'
Remove-Item "$cls\Seedster.Torrent", "$cls\Seedster.Magnet", 'HKCU:\Software\Seedster',
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Seedster' -Recurse -Force -ErrorAction SilentlyContinue
Remove-ItemProperty "$cls\.torrent\OpenWithProgids" -Name 'Seedster.Torrent' -ErrorAction SilentlyContinue
Remove-ItemProperty 'HKCU:\Software\RegisteredApplications' -Name 'Seedster' -ErrorAction SilentlyContinue

# This script lives inside the folder being removed, so delete it from a detached helper.
Start-Process cmd.exe -ArgumentList "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$dest`"" -WindowStyle Hidden
if (-not $Quiet) { [void][System.Windows.MessageBox]::Show('Seedster has been removed.', 'Uninstall Seedster') }
