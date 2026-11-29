; Установщик Voice Drop для Windows (Inno Setup 6.3+).
; Сборка: build-installer.bat  или  iscc voice-drop.iss  → ..\..\dist\VoiceDrop-Setup-<версия>.exe
; Версия берётся из файла VERSION в корне проекта (или /DAppVersion=...).
;
; Ставится без прав администратора. Копирует файлы в %LOCALAPPDATA%\Programs\Voice Drop,
; затем скрыто (без окна консоли) запускает install.ps1 -ProgressFile, который ставит Python
; с python.org (если его нет), создаёт окружение в %LOCALAPPDATA%\voice-drop, скачивает модель
; (~1 ГБ) и создаёт ярлыки. Ход работы показывается полосой прогресса мастера установки.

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

[Setup]
AppId={{9D5933DC-6B6B-43EF-93F8-AE2C247F6A5C}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Voice Drop
AppComments=Голосовой ввод по удержанию CapsLock (GigaAM-v3, локально)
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
ru.WelcomeLabel2=Будет установлен [name/ver].%n%nДержите CapsLock и говорите: речь распознаётся прямо на компьютере моделью GigaAM-v3, а текст вставляется туда, где стоит курсор.%n%nВо время установки будут скачаны Python 3.12 (если его нет) и модель распознавания (около 1 ГБ). Нужен интернет, это займёт несколько минут.

[InstallDelete]
; файлы старой версии под прежним названием
Type: filesandordirs; Name: "{localappdata}\Programs\LazyDictor"

[Files]
Source: "..\voice_drop_win.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\fetch_model.py";    DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_core.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_settings.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\core\voice_drop_i18n.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\VERSION";            DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\requirements\windows.lock"; DestDir: "{app}\requirements"; Flags: ignoreversion
Source: "..\..\requirements\windows.in";   DestDir: "{app}\requirements"; Flags: ignoreversion
Source: "..\install.ps1";       DestDir: "{app}"; Flags: ignoreversion
Source: "..\uninstall.ps1";     DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md";         DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.en.md";      DestDir: "{app}"; Flags: ignoreversion
Source: "voice-drop.ico";       DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "{localappdata}\voice-drop\venv\Scripts\pythonw.exe"; \
  Parameters: """{localappdata}\voice-drop\voice_drop_win.py"""; \
  WorkingDir: "{localappdata}\voice-drop"; Description: "Запустить Voice Drop"; \
  Flags: postinstall nowait; Check: SetupOk
; без skipifsilent: при обновлении из программы (VoiceDrop-Setup-*.exe /SILENT) она запустится снова

[UninstallRun]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\uninstall.ps1"""; \
  Flags: runhidden waituntilterminated; RunOnceId: "Voice DropCleanup"

[Code]
var
  SetupResult: Integer;   { -1: не запускалась, 0: успех, иначе код ошибки }

function SetupOk: Boolean;
begin
  Result := SetupResult = 0;
end;

function InitializeSetup: Boolean;
begin
  SetupResult := -1;
  Result := True;
end;

{ Читает «процент|текст» из файла (UTF-8 с BOM). }
function ReadState(const FileName: String; var Pct: Integer; var Text: String): Boolean;
var
  Lines: TArrayOfString;
  P: Integer;
begin
  Result := False;
  if not LoadStringsFromFile(FileName, Lines) then Exit;
  if GetArrayLength(Lines) = 0 then Exit;
  P := Pos('|', Lines[0]);
  if P = 0 then Exit;
  Pct := StrToIntDef(Copy(Lines[0], 1, P - 1), Pct);
  Text := Copy(Lines[0], P + 1, Length(Lines[0]));
  Result := True;
end;

procedure RunSetupScript;
var
  Page: TOutputProgressWizardPage;
  ProgressFile, DoneFile, LogFile, Params, Text, Msg, LastText: String;
  Pct, LastPct, Code, ResultCode, IdleTicks: Integer;
begin
  ProgressFile := ExpandConstant('{tmp}\voice-drop-progress.txt');
  DoneFile := ProgressFile + '.done';
  LogFile := ExpandConstant('{localappdata}\voice-drop\install-log.txt');
  DeleteFile(ProgressFile);
  DeleteFile(DoneFile);

  Page := CreateOutputProgressPage('Настройка Voice Drop',
    'Скачиваются Python, библиотеки и модель распознавания. Это займёт несколько минут.');
  Page.SetText('Запуск...', '');
  Page.SetProgress(0, 100);
  Page.Show;
  try
    Params := '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
      ExpandConstant('{app}\install.ps1') + '" -NoStart -ProgressFile "' + ProgressFile + '"';
    if not Exec('powershell.exe', Params, ExpandConstant('{app}'), SW_HIDE, ewNoWait, ResultCode) then
    begin
      SetupResult := 2;
      Msg := 'Не удалось запустить PowerShell: ' + SysErrorMessage(ResultCode);
    end
    else
    begin
      Pct := 0; LastPct := -1; LastText := '';
      IdleTicks := 0;
      while not FileExists(DoneFile) do
      begin
        if ReadState(ProgressFile, Pct, Text) and ((Pct <> LastPct) or (Text <> LastText)) then
        begin
          Page.SetText(Text, '');
          Page.SetProgress(Pct, 100);
          LastPct := Pct; LastText := Text;
          IdleTicks := 0;
        end;
        { без изменений 20 минут: считаем, что настройка зависла }
        IdleTicks := IdleTicks + 1;  { один шаг цикла ≈ 200 мс }
        if IdleTicks > 20 * 60 * 5 then
        begin
          SetupResult := 3;
          Msg := 'Настройка не отвечает больше 20 минут.';
          Break;
        end;
        Sleep(200);
        Page.SetProgress(LastPct, 100);  { обрабатывает сообщения окна, мастер не «замерзает» }
      end;
      if SetupResult < 0 then
      begin
        Code := 1; Msg := '';
        Sleep(300);
        if ReadState(DoneFile, Code, Msg) then SetupResult := Code else SetupResult := 1;
      end;
    end;
  finally
    Page.Hide;
  end;

  if SetupResult <> 0 then
  begin
    if MsgBox('Настройка Voice Drop не завершилась.' + #13#10#13#10 + Msg + #13#10#13#10 +
              'Проверьте подключение к интернету и запустите установщик снова.' + #13#10 +
              'Открыть журнал установки?', mbError, MB_YESNO) = IDYES then
      ShellExec('open', LogFile, '', '', SW_SHOWNORMAL, ewNoWait, ResultCode);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    RunSetupScript;
end;
