# Установка Voice Drop для Windows 10/11
# Запуск:
#   install.ps1                         обычный режим: окно консоли с выводом шагов (для отладки)
#   install.ps1 -ProgressFile <файл>    скрытый режим для VoiceDrop-Setup-*.exe: прогресс пишется
#                                       в файл строкой «процент|текст», итог — в <файл>.done строкой
#                                       «код|сообщение», подробный вывод — в %LOCALAPPDATA%\voice-drop\install-log.txt
param(
    [string]$ProgressFile = '',
    [switch]$NoStart          # не запускать программу в конце
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$Src    = Split-Path -Parent $MyInvocation.MyCommand.Path
$App    = Join-Path $env:LOCALAPPDATA 'voice-drop'
$Model  = 'gigaam-v3-e2e-rnnt'
$Hidden = [bool]$ProgressFile
$Utf8   = New-Object System.Text.UTF8Encoding($true)   # с BOM: так его надёжно читает Inno Setup

New-Item -ItemType Directory -Force -Path $App | Out-Null
if ($Hidden) {
    Start-Transcript -Path (Join-Path $App 'install-log.txt') -Force | Out-Null
}

function Write-Atomic($Path, $Text) {
    $tmp = "$Path.tmp"
    [IO.File]::WriteAllText($tmp, $Text, $Utf8)
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}

function Progress([int]$Pct, [string]$Text) {
    if ($Hidden) {
        try { Write-Atomic $ProgressFile "$Pct|$Text" } catch {}
    }
}

function Step([int]$Pct, [string]$Text) {
    Write-Host "`n==> $Text" -ForegroundColor Green
    Progress $Pct $Text
}

function Finish([int]$Code, [string]$Message) {
    if ($Hidden) {
        try { Write-Atomic "$ProgressFile.done" "$Code|$Message" } catch {}
        try { Stop-Transcript | Out-Null } catch {}
    }
    exit $Code
}

trap {
    Write-Host "`nОШИБКА: $_" -ForegroundColor Red
    Finish 1 "$_"
}

function Download-File($Url, $OutFile, [int]$Lo, [int]$Hi, [string]$What) {
    # Скачивание с прогрессом: «Python: 12.3 из 25.6 МБ (48%), 3.1 МБ/с»
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 30000
    $resp = $req.GetResponse()
    $total = $resp.ContentLength
    $in = $resp.GetResponseStream()
    $out = [IO.File]::Create($OutFile)
    try {
        $buf = New-Object byte[] 262144
        $done = 0L
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $last = -1000
        while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
            $out.Write($buf, 0, $n)
            $done += $n
            if ($sw.ElapsedMilliseconds - $last -ge 500) {
                $last = $sw.ElapsedMilliseconds
                $mb = $done / 1MB
                $speed = $mb / [Math]::Max($sw.Elapsed.TotalSeconds, 0.1)
                if ($total -gt 0) {
                    $frac = $done / $total
                    $text = '{0}: {1:N1} из {2:N1} МБ ({3}%), {4:N1} МБ/с' -f $What, $mb, ($total / 1MB), [int](100 * $frac), $speed
                    Progress ([int]($Lo + ($Hi - $Lo) * $frac)) $text
                } else {
                    $text = '{0}: {1:N1} МБ, {2:N1} МБ/с' -f $What, $mb, $speed
                    Progress $Lo $text
                }
                if (-not $Hidden) { Write-Host "`r  $text   " -NoNewline }
            }
        }
        Write-Host ("`r  Скачано {0:N1} МБ за {1:N0} с                    " -f ($done / 1MB), $sw.Elapsed.TotalSeconds)
    } finally {
        $out.Close(); $in.Close(); $resp.Close()
    }
}

function Find-Python {
    foreach ($v in '3.12', '3.13', '3.11', '3.10') {
        try {
            $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $p) { return "$p".Trim() }
        } catch {}
        $guess = Join-Path $env:LOCALAPPDATA ("Programs\Python\Python" + $v.Replace('.', '') + "\python.exe")
        if (Test-Path $guess) { return $guess }
    }
    return $null
}

function Run-Pip([string[]]$PipArgs, [int]$Lo, [int]$Hi) {
    # pip с прогрессом по строкам «Collecting/Downloading/Installing»; вывод идёт в лог/консоль
    $i = 0
    $script:PipHashMismatch = $false
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'   # stderr pip в PowerShell 5.1 иначе считается ошибкой
    & $venvPy -m pip @PipArgs --disable-pip-version-check --progress-bar off 2>&1 | ForEach-Object {
        $line = "$_"
        Write-Host $line
        if ($line -match 'DO NOT MATCH THE HASHES') { $script:PipHashMismatch = $true }
        if ($line -match '^\s*(Collecting|Downloading|Installing collected)\s+(\S+)') {
            $i++
            $pct = $Lo + [Math]::Min(($Hi - $Lo) - 1, [int]($i * ($Hi - $Lo) / 40))
            $name = if ($Matches[1] -eq 'Installing collected') { 'распаковка' } else { $Matches[2] }
            Progress $pct "Ставлю Python-пакеты: $name"
        }
    }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    return $code
}

# ---------------------------------------------------------------- 1. Python
Step 1 'Поиск Python'
$py = Find-Python
if (-not $py) {
    if (-not $Hidden -and (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Host 'Python 3.10-3.13 не найден, ставлю Python 3.12 через winget...'
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $py = Find-Python
    }
    if (-not $py) {
        # из установщика (ради прогресса) и без winget качаем напрямую с python.org
        $PyVer = '3.12.10'
        # SHA256 установщика; сверено с MD5 на https://www.python.org/downloads/release/python-31210/
        $PySha256 = '67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb'
        $PyUrl = "https://www.python.org/ftp/python/$PyVer/python-$PyVer-amd64.exe"
        $PyExe = Join-Path $env:TEMP "python-$PyVer-amd64.exe"
        Step 2 "Скачиваю Python $PyVer с python.org"
        Download-File $PyUrl $PyExe 2 18 'Скачиваю Python'
        $got = (Get-FileHash -LiteralPath $PyExe -Algorithm SHA256).Hash
        if ($got -ne $PySha256) {
            Remove-Item $PyExe -ErrorAction SilentlyContinue
            throw "Скачанный установщик Python повреждён или подменён (SHA256 $got). Попробуйте ещё раз или поставьте Python 3.12 с python.org вручную."
        }
        Step 18 'Устанавливаю Python (около минуты)'
        $p = Start-Process -FilePath $PyExe -Wait -PassThru -WindowStyle Hidden -ArgumentList @(
            '/quiet', 'InstallAllUsers=0', 'PrependPath=0', 'Include_launcher=1',
            'InstallLauncherAllUsers=0', 'Include_test=0', 'Include_doc=0', 'Shortcuts=0')
        Remove-Item $PyExe -ErrorAction SilentlyContinue
        if ($p.ExitCode -ne 0) { throw "Установщик Python завершился с кодом $($p.ExitCode)" }
        $py = Find-Python
    }
    if (-not $py) { throw 'Не удалось установить Python. Поставьте Python 3.12 с python.org и запустите установку снова.' }
}
Write-Host "  $py"

# ---------------------------------------------------------------- 2. программа и venv
Step 25 'Создаю окружение Python'
Get-Process pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like "$App*" } | Stop-Process -Force -ErrorAction SilentlyContinue
# переход со старой версии (sber-dictate)
$Old = Join-Path $env:LOCALAPPDATA 'sber-dictate'
$OldConf = Join-Path $env:APPDATA 'sber-dictate'
$NewConf = Join-Path $env:APPDATA 'voice-drop'
if (Test-Path $Old) {
    Write-Host '  Удаляю старую версию sber-dictate (настройки переношу)'
    Get-Process pythonw, python -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like "$Old*" } | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
    if ((Test-Path "$OldConf\args.txt") -and -not (Test-Path "$NewConf\args.txt")) {
        New-Item -ItemType Directory -Force -Path $NewConf | Out-Null
        Copy-Item "$OldConf\args.txt" "$NewConf\args.txt"
    }
    foreach ($dir in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('Programs'))) {
        Remove-Item (Join-Path $dir 'Голосовой ввод (sber-dictate).lnk') -ErrorAction SilentlyContinue
    }
    Remove-Item $Old, $OldConf -Recurse -Force -ErrorAction SilentlyContinue
}
# переход с LazyDictor (прежнее название программы)
$OldApp  = Join-Path $env:LOCALAPPDATA 'lazydictor'
$OldConf = Join-Path $env:APPDATA 'lazydictor'
if ((Test-Path $OldApp) -or (Test-Path $OldConf)) {
    Write-Host '  Переношу настройки со старой версии (LazyDictor)'
    Get-Process pythonw, python -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like "$OldApp*" } | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
    if ((Test-Path "$OldConf\args.txt") -and -not (Test-Path "$NewConf\args.txt")) {
        New-Item -ItemType Directory -Force -Path $NewConf | Out-Null
        Copy-Item "$OldConf\args.txt" "$NewConf\args.txt"
    }
    if ((Test-Path "$OldApp\venv\Scripts\python.exe") -and -not (Test-Path "$App\venv")) {
        try { Move-Item "$OldApp\venv" "$App\venv" -ErrorAction Stop; Write-Host '  Окружение Python перенесено' } catch {}
    }
    foreach ($dir in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('Programs'))) {
        Remove-Item (Join-Path $dir 'LazyDictor.lnk') -ErrorAction SilentlyContinue
    }
    Remove-Item $OldApp, $OldConf -Recurse -Force -ErrorAction SilentlyContinue
}
foreach ($ico in @((Join-Path $Src 'voice-drop.ico'), (Join-Path $Src 'installer\voice-drop.ico'))) {
    if (Test-Path $ico) { Copy-Item $ico (Join-Path $App 'voice-drop.ico') -Force; break }
}
Copy-Item (Join-Path $Src 'voice_drop_win.py') (Join-Path $App 'voice_drop_win.py') -Force
Copy-Item (Join-Path $Src 'fetch_model.py') (Join-Path $App 'fetch_model.py') -Force
# общий модуль: в установке лежит рядом, в исходниках — в core\
$core = Join-Path $Src 'voice_drop_core.py'
if (-not (Test-Path $core)) { $core = Join-Path (Split-Path -Parent $Src) 'core\voice_drop_core.py' }
Copy-Item $core (Join-Path $App 'voice_drop_core.py') -Force
Copy-Item (Join-Path (Split-Path -Parent $core) 'voice_drop_settings.py') (Join-Path $App 'voice_drop_settings.py') -Force
Copy-Item (Join-Path (Split-Path -Parent $core) 'voice_drop_i18n.py') (Join-Path $App 'voice_drop_i18n.py') -Force
# версия (для проверки обновлений): в установке лежит рядом, в исходниках — в корне проекта
$ver = Join-Path $Src 'VERSION'
if (-not (Test-Path $ver)) { $ver = Join-Path (Split-Path -Parent $Src) 'VERSION' }
Copy-Item $ver (Join-Path $App 'VERSION') -Force
$venvPy = Join-Path $App 'venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    & $py -m venv (Join-Path $App 'venv')
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать окружение Python' }
}

Step 28 'Ставлю Python-пакеты'
if ((Run-Pip @('install', '-q', '--upgrade', 'pip') 28 29) -ne 0) { throw 'Ошибка обновления pip' }
# Версии закреплены с хешами (requirements\windows.lock). Если так поставить не вышло
# (например, для новой версии Python ещё нет нужных сборок), ставим последние версии.
$Req = Join-Path $Src 'requirements'
if (-not (Test-Path $Req)) { $Req = Join-Path (Split-Path -Parent $Src) 'requirements' }   # запуск из исходников
if ((Run-Pip @('install', '--require-hashes', '-r', (Join-Path $Req 'windows.lock')) 29 45) -ne 0) {
    if ($script:PipHashMismatch) {
        throw 'Скачанный пакет не совпал с закреплённым хешем: он повреждён или подменён. Попробуйте ещё раз позже или через другую сеть.'
    }
    Write-Host '  Не удалось поставить закреплённые версии пакетов, ставлю последние (windows.in)' -ForegroundColor Yellow
    if ((Run-Pip @('install', '-r', (Join-Path $Req 'windows.in')) 29 45) -ne 0) {
        throw 'Ошибка установки Python-пакетов (нужен доступ к pypi.org)'
    }
}

# ---------------------------------------------------------------- 3. модель
Step 45 "Скачиваю модель $Model (один раз, около 1 ГБ)"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'
$env:PYTHONIOENCODING = 'utf-8'
$old = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $venvPy (Join-Path $App 'fetch_model.py') $Model $ProgressFile 45 97 2>&1 | ForEach-Object { Write-Host "$_" }
$code = $LASTEXITCODE
$ErrorActionPreference = $old
if ($code -ne 0) { throw 'Не удалось скачать модель (нужен доступ к huggingface.co)' }

# ---------------------------------------------------------------- 4. ярлыки
Step 97 'Создаю ярлыки: автозапуск и меню «Пуск»'
$pyw  = Join-Path $App 'venv\Scripts\pythonw.exe'
$main = Join-Path $App 'voice_drop_win.py'
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('Programs'))) {
    $lnk = $ws.CreateShortcut((Join-Path $dir 'Voice Drop.lnk'))
    $lnk.TargetPath = $pyw
    $lnk.Arguments = "`"$main`""
    $lnk.WorkingDirectory = $App
    $icon = Join-Path $App 'voice-drop.ico'
    $lnk.IconLocation = if (Test-Path $icon) { "$icon,0" } else { "$env:SystemRoot\System32\SndVol.exe,0" }
    $lnk.Description = 'Держите CapsLock и говорите'
    $lnk.Save()
}

# ---------------------------------------------------------------- 5. запуск
if (-not $NoStart) {
    Step 99 'Запускаю Voice Drop'
    Start-Process -FilePath $pyw -ArgumentList "`"$main`"" -WorkingDirectory $App
}
Progress 100 'Готово'
Write-Host ''
Write-Host 'Готово! В трее появится капля: серая - загрузка, синяя - можно говорить.' -ForegroundColor Green
Write-Host 'Держите CapsLock и говорите, отпустите - текст вставится в позицию курсора.'
Write-Host 'Shift+CapsLock - то же, но текст маленькими буквами, без пунктуации. Ctrl+CapsLock работает как обычный CapsLock.'
Write-Host "Настройки: $env:APPDATA\voice-drop\config.yaml   Лог: $App\log.txt"
Finish 0 'OK'
