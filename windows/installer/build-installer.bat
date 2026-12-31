@echo off
chcp 65001 >nul
setlocal EnableExtensions
rem Сборка установщика VoiceDrop-Setup-<версия>.exe (Inno Setup 6).
rem Запуск: двойной щелчок или  windows\installer\build-installer.bat [версия]
rem Результат: dist\VoiceDrop-Setup-<версия>.exe в корне проекта.

set "HERE=%~dp0"
set "ROOT=%HERE%..\.."

rem ---- версия: аргумент, иначе файл VERSION в корне проекта
set "VER=%~1"
if not defined VER if exist "%ROOT%\VERSION" set /p VER=<"%ROOT%\VERSION"
if not defined VER (
  echo ОШИБКА: не найден файл VERSION в корне проекта.
  goto :fail
)
for /f "tokens=* delims= " %%v in ("%VER%") do set "VER=%%v"

rem ---- ищем ISCC.exe
call :find_iscc
if not defined ISCC (
  echo Inno Setup 6 не найден, ставлю через winget...
  winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements
  call :find_iscc
)
if not defined ISCC (
  echo.
  echo ОШИБКА: не найден ISCC.exe. Установите Inno Setup 6 с https://jrsoftware.org/isdl.php
  goto :fail
)

rem ---- Python и библиотеки, которые войдут в установщик (нужен любой Python 3.12+ в PATH)
python "%ROOT%\tools\build_runtime.py" "%ROOT%\dist\runtime-windows"
if errorlevel 1 (
  echo ОШИБКА: не собралось окружение Python, см. сообщения выше.
  goto :fail
)

echo Inno Setup: %ISCC%
echo Версия:     %VER%
echo.
"%ISCC%" /DAppVersion=%VER% "%HERE%voice-drop.iss"
if errorlevel 1 (
  echo.
  echo ОШИБКА: сборка не удалась, см. сообщения выше.
  goto :fail
)

echo.
echo Готово: %ROOT%\dist\VoiceDrop-Setup-%VER%.exe
if exist "%ROOT%\dist" explorer "%ROOT%\dist"
pause
exit /b 0

:fail
pause
exit /b 1

:find_iscc
set "ISCC="
for %%p in (
  "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
  "%ProgramFiles%\Inno Setup 7\ISCC.exe"
  "%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe"
) do if not defined ISCC if exist "%%~p" set "ISCC=%%~p"
if not defined ISCC for /f "delims=" %%i in ('where iscc 2^>nul') do if not defined ISCC set "ISCC=%%i"
exit /b 0
