# Seedster installer: a small setup wizard (choose the folder, shortcuts, launch). Per-user, no admin rights needed.
#   -Quiet    no window; installs where it was installed before (used by the in-app updater)
#   -Dest     starting folder for the wizard (or the folder to use with -Quiet)
#   -DryRun   unpack only, touch nothing outside the folder (for tests)
#   -Auto     click Install by itself (for tests)
#   -Shot     save pictures of the wizard to this .png and exit (for tests)
param(
    [string]$Dest = '',
    [switch]$Quiet,         # also switched on by the environment variable SEEDSTER_QUIET=1
    [switch]$DryRun,
    [switch]$Auto,
    [string]$Shot = ''
)
$ErrorActionPreference = 'Stop'
if ($env:SEEDSTER_QUIET -eq '1') { $Quiet = $true }
if ($env:SEEDSTER_DRYRUN -eq '1') { $DryRun = $true }
if ($env:SEEDSTER_DEST) { $Dest = $env:SEEDSTER_DEST }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$version = (Get-Content (Join-Path $here 'version.txt') -Raw).Trim()
$appName = 'Seedster'
$uKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$appName"
$oldKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WireLime'   # this app's name before the rename

function Get-Reg($key, $name) { try { (Get-ItemProperty $key -ErrorAction Stop).$name } catch { $null } }

# Where to install by default: where it already is, else the usual per-user place.
$remembered = Get-Reg $uKey 'InstallLocation'
if (-not $Dest) {
    $Dest = if ($remembered) { Split-Path $remembered -Parent } else { Join-Path $env:LOCALAPPDATA 'Programs' }
}

function Resolve-Target([string]$chosen) {
    # Always a folder named Seedster, so a wrong pick like "Documents" can never be wiped on upgrade.
    $chosen = $chosen.Trim().Trim('"').TrimEnd('\')
    if (-not $chosen) { return $null }
    if ((Split-Path $chosen -Leaf) -eq $appName) { return $chosen }
    return (Join-Path $chosen $appName)
}

function Stop-App([string]$name) {
    Get-Process $name -ErrorAction SilentlyContinue | ForEach-Object { [void]$_.CloseMainWindow() }
    Start-Sleep -Seconds 2
    Get-Process $name -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 400
}

function Remove-Legacy {
    # The old WireLime install goes away; its settings are carried over by Seedster on first start.
    $loc = Get-Reg $oldKey 'InstallLocation'
    $hadAutostart = $null -ne (Get-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' 'WireLime')
    Stop-App 'WireLime'
    foreach ($l in @((Join-Path ([Environment]::GetFolderPath('Programs')) 'WireLime.lnk'),
                     (Join-Path ([Environment]::GetFolderPath('Desktop')) 'WireLime.lnk'))) {
        Remove-Item $l -Force -ErrorAction SilentlyContinue
    }
    $cls = 'HKCU:\Software\Classes'
    Remove-Item "$cls\WireLime.Torrent", "$cls\WireLime.Magnet", 'HKCU:\Software\WireLime', $oldKey -Recurse -Force -ErrorAction SilentlyContinue
    Remove-ItemProperty "$cls\.torrent\OpenWithProgids" -Name 'WireLime.Torrent' -ErrorAction SilentlyContinue
    Remove-ItemProperty 'HKCU:\Software\RegisteredApplications' -Name 'WireLime' -ErrorAction SilentlyContinue
    Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'WireLime' -ErrorAction SilentlyContinue
    if ($loc -and (Split-Path $loc -Leaf) -eq 'WireLime' -and (Test-Path (Join-Path $loc 'WireLime.exe'))) {
        Remove-Item $loc -Recurse -Force -ErrorAction SilentlyContinue
    }
    return $hadAutostart
}

# $progress is called with (percent, text); $desktop says whether to make a desktop shortcut.
function Install-App([string]$target, [bool]$desktop, [scriptblock]$progress) {
    & $progress 5 'Preparing...'
    if (Test-Path $target) {
        $existing = @(Get-ChildItem $target -Force -ErrorAction SilentlyContinue)
        if ($existing.Count -gt 0 -and -not (Test-Path (Join-Path $target "$appName.exe"))) {
            throw "That folder already has other files in it, so Seedster won't unpack there. Pick an empty folder or a new one."
        }
    }
    $hadOldAutostart = $false
    if (-not $DryRun) {
        & $progress 10 'Closing any running copy...'
        Stop-App $appName
        if (Get-Reg $oldKey 'InstallLocation') {
            & $progress 18 'Replacing the old WireLime install...'
            $hadOldAutostart = Remove-Legacy
        }
    }
    if ((Test-Path $target) -and (Test-Path (Join-Path $target "$appName.exe"))) { Remove-Item $target -Recurse -Force }
    New-Item -ItemType Directory -Path $target -Force | Out-Null

    & $progress 25 'Copying program files...'
    $tar = Start-Process tar.exe -ArgumentList @('-xf', "`"$(Join-Path $here 'Seedster-app.zip')`"", '-C', "`"$target`"") `
        -PassThru -WindowStyle Hidden
    $pct = 25
    while (-not $tar.HasExited) {
        if ($pct -lt 80) { $pct += 1 }
        & $progress $pct 'Copying program files...'
        Start-Sleep -Milliseconds 120
    }
    if ($tar.ExitCode -ne 0) { throw 'Could not unpack the program files.' }
    Copy-Item (Join-Path $here 'uninstall.ps1') $target -Force
    $exe = Join-Path $target "$appName.exe"
    if (-not (Test-Path $exe)) { throw "$appName.exe is missing after unpacking." }
    if ($DryRun) { & $progress 100 'Done (dry run).'; return $exe }

    & $progress 85 'Making shortcuts...'
    $sh = New-Object -ComObject WScript.Shell
    $links = @(Join-Path ([Environment]::GetFolderPath('Programs')) "$appName.lnk")
    if ($desktop) { $links += (Join-Path ([Environment]::GetFolderPath('Desktop')) "$appName.lnk") }
    foreach ($l in $links) {
        $s = $sh.CreateShortcut($l)
        $s.TargetPath = $exe; $s.WorkingDirectory = $target; $s.IconLocation = $exe; $s.Description = $appName
        $s.Save()
    }
    if (-not $desktop) { Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) "$appName.lnk") -Force -ErrorAction SilentlyContinue }

    & $progress 92 'Registering .torrent files and magnet links...'
    $cls = 'HKCU:\Software\Classes'
    $cmd = "`"$exe`" `"%1`""
    New-Item "$cls\Seedster.Torrent\shell\open\command" -Force | Out-Null
    Set-ItemProperty "$cls\Seedster.Torrent" -Name '(default)' -Value 'Torrent file'
    New-Item "$cls\Seedster.Torrent\DefaultIcon" -Force | Out-Null
    Set-ItemProperty "$cls\Seedster.Torrent\DefaultIcon" -Name '(default)' -Value "$exe,0"
    Set-ItemProperty "$cls\Seedster.Torrent\shell\open\command" -Name '(default)' -Value $cmd
    New-Item "$cls\Seedster.Magnet\shell\open\command" -Force | Out-Null
    Set-ItemProperty "$cls\Seedster.Magnet" -Name '(default)' -Value 'URL:Magnet Link'
    Set-ItemProperty "$cls\Seedster.Magnet" -Name 'URL Protocol' -Value ''
    Set-ItemProperty "$cls\Seedster.Magnet\shell\open\command" -Name '(default)' -Value $cmd
    New-Item "$cls\.torrent\OpenWithProgids" -Force | Out-Null
    New-ItemProperty "$cls\.torrent\OpenWithProgids" -Name 'Seedster.Torrent' -Value '' -PropertyType String -Force | Out-Null
    $cap = 'HKCU:\Software\Seedster\Capabilities'
    New-Item "$cap\FileAssociations" -Force | Out-Null
    New-Item "$cap\UrlAssociations" -Force | Out-Null
    Set-ItemProperty $cap -Name 'ApplicationName' -Value $appName
    Set-ItemProperty $cap -Name 'ApplicationDescription' -Value 'Torrent search and download client'
    Set-ItemProperty "$cap\FileAssociations" -Name '.torrent' -Value 'Seedster.Torrent'
    Set-ItemProperty "$cap\UrlAssociations" -Name 'magnet' -Value 'Seedster.Magnet'
    New-Item 'HKCU:\Software\RegisteredApplications' -Force | Out-Null
    Set-ItemProperty 'HKCU:\Software\RegisteredApplications' -Name $appName -Value 'Software\Seedster\Capabilities'
    if ($hadOldAutostart) {   # keep "start with Windows" if the old app had it
        Set-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name $appName -Value "`"$exe`""
    }

    & $progress 97 'Adding it to Apps and features...'
    New-Item $uKey -Force | Out-Null
    $size = [int]((Get-ChildItem $target -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
    Set-ItemProperty $uKey -Name 'DisplayName' -Value $appName
    Set-ItemProperty $uKey -Name 'DisplayVersion' -Value $version
    Set-ItemProperty $uKey -Name 'Publisher' -Value 'Seedster'
    Set-ItemProperty $uKey -Name 'InstallLocation' -Value $target
    Set-ItemProperty $uKey -Name 'DisplayIcon' -Value $exe
    Set-ItemProperty $uKey -Name 'URLInfoAbout' -Value 'https://github.com/Prodigy488/Seedster'
    Set-ItemProperty $uKey -Name 'UninstallString' -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$target\uninstall.ps1`""
    Set-ItemProperty $uKey -Name 'EstimatedSize' -Value $size -Type DWord
    Set-ItemProperty $uKey -Name 'NoModify' -Value 1 -Type DWord
    Set-ItemProperty $uKey -Name 'NoRepair' -Value 1 -Type DWord
    & $progress 100 'Done.'
    return $exe
}

# ---- quiet mode (the in-app updater) --------------------------------------------------------------------------
if ($Quiet) {
    try {
        $target = Resolve-Target $Dest
        $hadDesktop = (-not $remembered) -or (Test-Path (Join-Path ([Environment]::GetFolderPath('Desktop')) "$appName.lnk"))
        $exe = Install-App $target $hadDesktop { param($p, $t) }
        if (-not $DryRun) { Start-Process $exe }
        exit 0
    } catch { exit 1 }
}

# ---- the wizard -----------------------------------------------------------------------------------------------
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms
$hasOld = [bool](Get-Reg $oldKey 'InstallLocation')
$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Seedster Setup" Width="620" Height="470" ResizeMode="NoResize" WindowStartupLocation="CenterScreen"
        Background="#0f1620" FontFamily="Segoe UI" FontSize="13" Foreground="#e6edf5">
  <Window.Resources>
    <Style TargetType="Button">
      <Setter Property="Foreground" Value="#e6edf5"/>
      <Setter Property="Background" Value="#243245"/>
      <Setter Property="Padding" Value="18,7"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template"><Setter.Value>
        <ControlTemplate TargetType="Button">
          <Border x:Name="b" Background="{TemplateBinding Background}" CornerRadius="6" Padding="{TemplateBinding Padding}">
            <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property="IsMouseOver" Value="True"><Setter TargetName="b" Property="Opacity" Value="0.85"/></Trigger>
            <Trigger Property="IsEnabled" Value="False"><Setter TargetName="b" Property="Opacity" Value="0.4"/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value></Setter>
    </Style>
    <Style TargetType="CheckBox"><Setter Property="Foreground" Value="#e6edf5"/><Setter Property="Margin" Value="0,4,0,0"/></Style>
  </Window.Resources>
  <Grid Margin="28,22,28,20">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/><RowDefinition Height="*"/><RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <StackPanel Grid.Row="0" Orientation="Horizontal">
      <Border Width="52" Height="52" CornerRadius="26" Margin="0,0,14,0">
        <Border.Background><RadialGradientBrush GradientOrigin="0.35,0.3"><GradientStop Color="#e6ff7a" Offset="0"/><GradientStop Color="#8fe300" Offset="0.5"/><GradientStop Color="#2f8f00" Offset="1"/></RadialGradientBrush></Border.Background>
        <TextBlock Text="S" FontSize="30" FontWeight="Bold" Foreground="White" HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <StackPanel VerticalAlignment="Center">
        <TextBlock FontSize="26"><Run Text="Seed" Foreground="#e6edf5"/><Run Text="ster" FontWeight="Bold" Foreground="#a6e22e"/></TextBlock>
        <TextBlock x:Name="ver" Foreground="#8fa3b8"/>
      </StackPanel>
    </StackPanel>
    <Grid Grid.Row="1" Margin="0,20,0,0">
      <StackPanel x:Name="page1">
        <TextBlock TextWrapping="Wrap" Foreground="#c5d1de" Text="Search, stream and download over BitTorrent, with a 2000s file-sharing feel. Setup installs Seedster for your account only; no administrator rights are needed."/>
        <TextBlock Margin="0,18,0,6" FontWeight="SemiBold" Text="Install into this folder"/>
        <Grid>
          <Grid.ColumnDefinitions><ColumnDefinition Width="*"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions>
          <TextBox x:Name="folder" Padding="8,7" Background="#1a2536" Foreground="#e6edf5" BorderBrush="#33465f" CaretBrush="White"/>
          <Button x:Name="browse" Grid.Column="1" Margin="8,0,0,0" Content="Browse..."/>
        </Grid>
        <TextBlock x:Name="final" Margin="0,6,0,0" Foreground="#8fa3b8" TextWrapping="Wrap"/>
        <TextBlock x:Name="oldnote" Margin="0,10,0,0" Foreground="#ffd166" TextWrapping="Wrap" Visibility="Collapsed"
                   Text="The old WireLime is installed. Setup replaces it, and Seedster keeps your settings and themes."/>
        <CheckBox x:Name="desk" IsChecked="True" Margin="0,16,0,0" Content="Create a desktop shortcut"/>
      </StackPanel>
      <StackPanel x:Name="page2" Visibility="Collapsed" VerticalAlignment="Center">
        <TextBlock x:Name="status" Margin="0,0,0,8" FontSize="15" Text="Installing..."/>
        <ProgressBar x:Name="bar" Height="10" Minimum="0" Maximum="100" Foreground="#a6e22e" Background="#1a2536" BorderThickness="0"/>
        <TextBlock x:Name="detail" Margin="0,12,0,0" Foreground="#c5d1de" TextWrapping="Wrap"/>
        <CheckBox x:Name="launch" IsChecked="True" Visibility="Collapsed" Margin="0,18,0,0" Content="Start Seedster now"/>
      </StackPanel>
    </Grid>
    <Grid Grid.Row="2" Margin="0,16,0,0">
      <TextBlock VerticalAlignment="Center" Foreground="#6f8196" FontSize="11" TextWrapping="Wrap" Width="330" HorizontalAlignment="Left"
                 Text="Made with Claude (AI). Only search for and download content you have the right to share."/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="cancel" Content="Cancel" Margin="0,0,10,0"/>
        <Button x:Name="install" Content="Install" Background="#a6e22e" Foreground="#10200a" FontWeight="SemiBold"/>
      </StackPanel>
    </Grid>
  </Grid>
</Window>
'@
$win = [Windows.Markup.XamlReader]::Parse($xaml)
$ui = @{}
foreach ($n in 'ver', 'page1', 'folder', 'browse', 'final', 'oldnote', 'desk', 'launch', 'page2', 'status', 'bar', 'detail', 'cancel', 'install') { $ui[$n] = $win.FindName($n) }
$ui.ver.Text = "Version $version"
$ui.folder.Text = $Dest
if ($hasOld) { $ui.oldnote.Visibility = 'Visible' }
$state = @{ done = $false; exe = $null }

function Update-Final {
    $t = Resolve-Target $ui.folder.Text
    $ui.final.Text = if ($t) { "Seedster will be installed to:  $t" } else { 'Pick a folder.' }
    $ui.install.IsEnabled = [bool]$t
}
Update-Final
$ui.folder.Add_TextChanged({ Update-Final })
$ui.browse.Add_Click({
    $d = New-Object System.Windows.Forms.FolderBrowserDialog
    $d.Description = 'Choose where to install Seedster (a "Seedster" folder is created inside it)'
    $d.SelectedPath = $ui.folder.Text
    if ($d.ShowDialog() -eq 'OK') { $ui.folder.Text = $d.SelectedPath }
})
$ui.cancel.Add_Click({ $win.Close() })
function Pump { $win.Dispatcher.Invoke([Action]{}, [System.Windows.Threading.DispatcherPriority]::Background) }
function Save-Picture([string]$path) {
    $win.UpdateLayout()
    $rtb = New-Object System.Windows.Media.Imaging.RenderTargetBitmap ([int]$win.ActualWidth), ([int]$win.ActualHeight), 96, 96, ([System.Windows.Media.PixelFormats]::Pbgra32)
    $rtb.Render($win)
    $enc = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
    $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($rtb))
    $fs = [IO.File]::Create($path); $enc.Save($fs); $fs.Close()
}
$ui.install.Add_Click({
    if ($state.done) {
        if ($ui.launch.IsChecked -and $state.exe -and -not $DryRun) { Start-Process $state.exe }
        $win.Close(); return
    }
    $target = Resolve-Target $ui.folder.Text
    $desktop = [bool]$ui.desk.IsChecked
    $ui.page1.Visibility = 'Collapsed'; $ui.page2.Visibility = 'Visible'
    $ui.install.IsEnabled = $false; $ui.cancel.IsEnabled = $false
    Pump
    try {
        $state.exe = Install-App $target $desktop { param($p, $t) $ui.bar.Value = $p; $ui.detail.Text = $t; Pump }
        $ui.status.Text = 'Seedster is installed'
        $ui.detail.Text = "Installed to $target"
        $state.done = $true
        $ui.launch.Visibility = 'Visible'
        $ui.install.Content = 'Finish'; $ui.install.IsEnabled = $true
    } catch {
        $ui.status.Text = 'Setup could not finish'
        $ui.detail.Text = $_.Exception.Message
        $ui.cancel.IsEnabled = $true; $ui.cancel.Content = 'Close'
    }
})
if ($Shot -or $Auto) {
    $win.Add_ContentRendered({
        if ($Shot) { Save-Picture $Shot }
        if ($Auto) {
            $ui.install.RaiseEvent((New-Object System.Windows.RoutedEventArgs ([System.Windows.Controls.Primitives.ButtonBase]::ClickEvent)))
            if ($Shot) { Save-Picture ($Shot -replace '\.png$', '-done.png') }
            $win.Close()
        }
        elseif ($Shot) { $win.Close() }
    })
}
[void]$win.ShowDialog()
if (($Auto -or $Shot) -and -not ($state.done -or ($Shot -and -not $Auto))) { exit 2 }
