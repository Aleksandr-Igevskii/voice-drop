; Установщик Voice Drop для Windows (Inno Setup 6.3+).
; Сборка: build-installer.bat  или  iscc voice-drop.iss  → ..\..\dist\VoiceDrop-Setup-<версия>.exe
; Версия берётся из файла VERSION в корне проекта (или /DAppVersion=...).
;
; Ставится без прав администратора в %LOCALAPPDATA%\Programs\Voice Drop. Python и библиотеки лежат
; внутри установщика (..\..\dist\runtime-windows, собирает tools\build_runtime.py), при установке
; ничего не скачивается. Модель (~850 МБ) скачивает сама программа при первом запуске
; в %LOCALAPPDATA%\voice-drop\models.

#ifndef AppVersion
  #define VerFile FileOpen(AddBackslash(SourcePath) + "..\..\VERSION")
  #if !VerFile
    #error Не найден файл VERSION в корне проекта
  #endif
  #define AppVersion Trim(FileRead(VerFile))
  #expr FileClose(VerFile)
  #undef VerFile
#endif
#define AppName "Voice Drop"
#define Runtime "..\..\dist\runtime-windows"
#if !FileExists(AddBackslash(SourcePath) + Runtime + "\pythonw.exe")
  #error Нет окружения Python: выполните в корне проекта  python tools\build_runtime.py dist\runtime-windows
#endif

[Setup]
AppId={{9D5933DC-6B6B-43EF-93F8-AE2C247F6A5C}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Voice Drop
AppComments=Голосовой ввод по удержанию CapsLock (GigaAM, локально)
DefaultDirName={localappdata}\Programs\{#AppName}
DisableDirPage=yes
; AppId прежний (LazyDictor): установка заменяет старую запись в «Приложениях», но в новую папку
UsePreviousAppDir=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\dist
OutputBaseFilename=VoiceDrop-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=voice-drop.ico
UninstallDisplayIcon={app}\voice-drop.ico
UninstallDisplayName={#AppName}
CloseApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
ru.WelcomeLabel2=Будет установлен [name/ver].%n%nДержите CapsLock и говорите: речь распознаётся прямо на компьютере моделью GigaAM, а текст вставляется туда, где стоит курсор.%n%nPython и библиотеки уже внутри. При первом запуске программа один раз скачает модель распознавания (около 850 МБ), дальше интернет не нужен.

[InstallDelete]
; файлы старой версии под прежним названием
Type: filesandordirs; Name: "{localappdata}\Programs\LazyDictor"
; прежнее окружение целиком: новые библиотеки не должны смешаться со старыми
Type: filesandordirs; Name: "{app}\python"
; до версии 1.8 программа и окружение Python ставились в каталог данных
Type: filesandordirs; Name: "{localappdata}\voice-drop\venv"
Type: filesandordirs; Name: "{localappdata}\voice-drop\__pycache__"
Type: files; Name: "{localappdata}\voice-drop\voice_drop_*.py"
Type: files; Name: "{localappdata}\voice-drop\fetch_model.py"
Type: files; Name: "{localappdata}\voice-drop\voice-drop.ico"
Type: files; Name: "{localappdata}\voice-drop\VERSION"
Type: files; Name: "{localappdata}\voice-drop\install-log.txt"
Type: files; Name: "{app}\install.ps1"
Type: files; Name: "{app}\fetch_model.py"
Type: filesandordirs; Name: "{app}\requirements"

[Files]
Source: "prepare.ps1"; Flags: dontcopy
Source: "{#Runtime}\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\voice_drop_win.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_core.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_models.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_settings.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_i18n.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\VERSION";            DestDir: "{app}"; Flags: ignoreversion
Source: "..\uninstall.ps1";     DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md";         DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.en.md";      DestDir: "{app}"; Flags: ignoreversion
Source: "voice-drop.ico";       DestDir: "{app}"; Flags: ignoreversion

[Icons]
; ярлык автозапуска программа сама убирает, если автозапуск выключен в настройках
Name: "{userprograms}\Voice Drop"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\voice_drop_win.py"""; \
  WorkingDir: "{app}"; IconFilename: "{app}\voice-drop.ico"; Comment: "Держите CapsLock и говорите"
Name: "{userstartup}\Voice Drop"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\voice_drop_win.py"""; \
  WorkingDir: "{app}"; IconFilename: "{app}\voice-drop.ico"; Comment: "Держите CapsLock и говорите"

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\voice_drop_win.py"""; WorkingDir: "{app}"; \
  Description: "Запустить Voice Drop"; Flags: postinstall nowait
; без skipifsilent: при обновлении из программы (VoiceDrop-Setup-*.exe /SILENT) она запустится снова

[UninstallDelete]
; байт-код, который Python мог создать рядом с программой
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\python"

[UninstallRun]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\uninstall.ps1"""; \
  Flags: runhidden waituntilterminated; RunOnceId: "Voice DropCleanup"

[Code]
{ До удаления старых файлов и копирования новых: остановить программу, иначе её файлы заняты. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  ExtractTemporaryFile('prepare.ps1');
  if not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
      ExpandConstant('{tmp}\prepare.ps1') + '" -App "' + ExpandConstant('{app}') + '"', '',
      SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Log('prepare.ps1 не запустился: ' + SysErrorMessage(ResultCode));
end;
