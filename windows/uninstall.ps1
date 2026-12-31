# Удаление Voice Drop
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$App = Join-Path $env:LOCALAPPDATA 'voice-drop'

Get-Process pythonw, python -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like "$App\*" -or $_.Path -like "$PSScriptRoot\*" } | Stop-Process -Force
Start-Sleep -Milliseconds 500
foreach ($dir in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('Programs'))) {
    Remove-Item (Join-Path $dir 'Voice Drop.lnk') -ErrorAction SilentlyContinue
}
Remove-Item $App -Recurse -Force -ErrorAction SilentlyContinue
Write-Host 'Voice Drop удалён.'
Write-Host "Настройки остались в $env:APPDATA\voice-drop. Модели удалены вместе с программой; скачанные до версии 1.8 лежат в $env:USERPROFILE\.cache\huggingface."
