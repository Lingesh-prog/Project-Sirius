$ErrorActionPreference = 'Stop'
$launcher = Join-Path $PSScriptRoot 'Start-SIRIUS.cmd'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$destination = Join-Path $desktop 'SIRIUS.lnk'
if (Test-Path -LiteralPath $destination) { throw "A SIRIUS shortcut already exists at $destination." }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($destination)
$shortcut.TargetPath = $launcher
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Description = 'Start the local SIRIUS personal assistant'
$shortcut.Save()
Write-Host "Created $destination"
