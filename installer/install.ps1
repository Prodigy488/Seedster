# WireLime per-user installer (no admin rights needed).
param(
    [string]$Dest = (Join-Path $env:LOCALAPPDATA 'Programs\WireLime'),
    [switch]$Quiet
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$version = (Get-Content (Join-Path $here 'version.txt') -Raw).Trim()

function Show([string]$text, [string]$title = 'WireLime Setup') {
    if ($Quiet) { Write-Host $text; return }
    Add-Type -AssemblyName PresentationFramework
    [void][System.Windows.MessageBox]::Show($text, $title)
}

try {
    if ((Split-Path $Dest -Leaf) -ne 'WireLime') { throw "Refusing to install into '$Dest' (folder must be named WireLime)." }

    # Close a running copy (upgrade).
    Get-Process WireLime -ErrorAction SilentlyContinue | ForEach-Object { [void]$_.CloseMainWindow() }
    Start-Sleep -Seconds 2
    Get-Process WireLime -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500

    if (Test-Path $Dest) { Remove-Item $Dest -Recurse -Force }
    New-Item -ItemType Directory -Path $Dest -Force | Out-Null
    & tar.exe -xf (Join-Path $here 'WireLime-app.zip') -C $Dest
    if ($LASTEXITCODE -ne 0) { throw 'Could not unpack the program files.' }
    Copy-Item (Join-Path $here 'uninstall.ps1') $Dest -Force
    $exe = Join-Path $Dest 'WireLime.exe'
    if (-not (Test-Path $exe)) { throw 'WireLime.exe is missing after unpacking.' }

    # Shortcuts
    $sh = New-Object -ComObject WScript.Shell
    $links = @(
        (Join-Path ([Environment]::GetFolderPath('Programs')) 'WireLime.lnk'),
        (Join-Path ([Environment]::GetFolderPath('Desktop')) 'WireLime.lnk'))
    foreach ($l in $links) {
        $s = $sh.CreateShortcut($l)
        $s.TargetPath = $exe; $s.WorkingDirectory = $Dest; $s.IconLocation = $exe; $s.Description = 'WireLime'
        $s.Save()
    }

    # File / link handlers (offered in Windows "Default apps"; not forced).
    $cls = 'HKCU:\Software\Classes'
    $cmd = "`"$exe`" `"%1`""
    New-Item "$cls\WireLime.Torrent\shell\open\command" -Force | Out-Null
    Set-ItemProperty "$cls\WireLime.Torrent" -Name '(default)' -Value 'Torrent file'
    New-Item "$cls\WireLime.Torrent\DefaultIcon" -Force | Out-Null
    Set-ItemProperty "$cls\WireLime.Torrent\DefaultIcon" -Name '(default)' -Value "$exe,0"
    Set-ItemProperty "$cls\WireLime.Torrent\shell\open\command" -Name '(default)' -Value $cmd
    New-Item "$cls\WireLime.Magnet\shell\open\command" -Force | Out-Null
    Set-ItemProperty "$cls\WireLime.Magnet" -Name '(default)' -Value 'URL:Magnet Link'
    Set-ItemProperty "$cls\WireLime.Magnet" -Name 'URL Protocol' -Value ''
    Set-ItemProperty "$cls\WireLime.Magnet\shell\open\command" -Name '(default)' -Value $cmd
    New-Item "$cls\.torrent\OpenWithProgids" -Force | Out-Null
    New-ItemProperty "$cls\.torrent\OpenWithProgids" -Name 'WireLime.Torrent' -Value '' -PropertyType String -Force | Out-Null
    $cap = 'HKCU:\Software\WireLime\Capabilities'
    New-Item "$cap\FileAssociations" -Force | Out-Null
    New-Item "$cap\UrlAssociations" -Force | Out-Null
    Set-ItemProperty $cap -Name 'ApplicationName' -Value 'WireLime'
    Set-ItemProperty $cap -Name 'ApplicationDescription' -Value 'Torrent search and download client'
    Set-ItemProperty "$cap\FileAssociations" -Name '.torrent' -Value 'WireLime.Torrent'
    Set-ItemProperty "$cap\UrlAssociations" -Name 'magnet' -Value 'WireLime.Magnet'
    New-Item 'HKCU:\Software\RegisteredApplications' -Force | Out-Null
    Set-ItemProperty 'HKCU:\Software\RegisteredApplications' -Name 'WireLime' -Value 'Software\WireLime\Capabilities'

    # Add/Remove Programs entry
    $u = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WireLime'
    New-Item $u -Force | Out-Null
    $size = [int]((Get-ChildItem $Dest -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
    Set-ItemProperty $u -Name 'DisplayName' -Value 'WireLime'
    Set-ItemProperty $u -Name 'DisplayVersion' -Value $version
    Set-ItemProperty $u -Name 'Publisher' -Value 'WireLime'
    Set-ItemProperty $u -Name 'InstallLocation' -Value $Dest
    Set-ItemProperty $u -Name 'DisplayIcon' -Value $exe
    Set-ItemProperty $u -Name 'UninstallString' -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Dest\uninstall.ps1`""
    Set-ItemProperty $u -Name 'EstimatedSize' -Value $size -Type DWord
    Set-ItemProperty $u -Name 'NoModify' -Value 1 -Type DWord
    Set-ItemProperty $u -Name 'NoRepair' -Value 1 -Type DWord

    Show "WireLime $version is installed.`n`nFind it in the Start menu or on your desktop."
    if (-not $Quiet) { Start-Process $exe }
} catch {
    Show "Installation failed:`n`n$($_.Exception.Message)"
    exit 1
}
