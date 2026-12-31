# Перед копированием файлов (вызывает voice-drop.iss, скрыто): останавливает работающую программу
# и переносит настройки из версий с прежними названиями (sber-dictate, LazyDictor).
param([string]$App)          # каталог программы, {app}
$ErrorActionPreference = 'SilentlyContinue'
$Data = Join-Path $env:LOCALAPPDATA 'voice-drop'
$Conf = Join-Path $env:APPDATA 'voice-drop'
$OldNames = 'sber-dictate', 'lazydictor'

# До версии 1.8 Python лежал в $Data\venv, теперь в $App\python
$roots = @($App, $Data) + ($OldNames | ForEach-Object { Join-Path $env:LOCALAPPDATA $_ })
$running = @(Get-Process pythonw, python | Where-Object {
    $path = $_.Path
    $path -and ($roots | Where-Object { $path.StartsWith("$_\", [StringComparison]::OrdinalIgnoreCase) })
})
if ($running) {
    $running | Stop-Process -Force
    $running | Wait-Process -Timeout 10
}

foreach ($name in $OldNames) {
    $oldApp  = Join-Path $env:LOCALAPPDATA $name
    $oldConf = Join-Path $env:APPDATA $name
    if (-not ((Test-Path $oldApp) -or (Test-Path $oldConf))) { continue }
    if ((Test-Path "$oldConf\args.txt") -and -not (Test-Path "$Conf\args.txt") -and -not (Test-Path "$Conf\config.yaml")) {
        New-Item -ItemType Directory -Force -Path $Conf | Out-Null
        Copy-Item "$oldConf\args.txt" "$Conf\args.txt"
    }
    foreach ($dir in [Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('Programs')) {
        Remove-Item (Join-Path $dir 'Голосовой ввод (sber-dictate).lnk'), (Join-Path $dir 'LazyDictor.lnk')
    }
    Remove-Item $oldApp, $oldConf -Recurse -Force
}
exit 0
