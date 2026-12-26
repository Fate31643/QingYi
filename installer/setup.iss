; 轻译（QingYi）标准安装包 Inno Setup 脚本
; 由 installer/build_installer.py 调用 ISCC.exe /DMyAppVersion=<版本> 编译
; 本文件必须保存为 UTF-8 带 BOM（Inno Setup 6 无 BOM 会把中文按 ANSI 读成乱码）

#define MyAppName      "轻译"
#define MyAppId        "QingYi.Desktop"
#define MyAppPublisher "Fate31643"
#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif
#define MyAppExeName   "QingYi.exe"
#define MyAppPayload   "..\dist_installer\QingYi"
#define MyOcrSource    "..\components\ocr"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/Fate31643/QingYi
AppSupportURL=https://github.com/Fate31643/QingYi/issues
AppUpdatesURL=https://github.com/Fate31643/QingYi/releases
VersionInfoVersion={#MyAppVersion}.0
DefaultDirName={localappdata}\Programs\QingYi
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\release
OutputBaseFilename=QingYi_Setup_v{#MyAppVersion}
SetupIconFile=..\assets\logo.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName={#MyAppName} {#MyAppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallFilesDir={app}\uninstall
CreateUninstallRegKey=yes
CloseApplications=force
RestartApplications=no
MinVersion=10.0
LanguageDetectionMethod=uilanguage

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"; Flags: checkedonce

[Files]
Source: "{#MyAppPayload}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MyAppPayload}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#MyOcrSource}\*"; DestDir: "{app}\components\ocr"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; 覆盖升级时先清旧运行库与旧 OCR 目录，避免残留旧 DLL 混版；不动根目录可能的便携 config.json
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\components\ocr"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
var
  OldAutoStartExists: Boolean;
  OldAutoStartCmd: String;

const
  RUN_KEY = 'Software\Microsoft\Windows\CurrentVersion\Run';

procedure KillOneImage(ImageName: String);
var
  ResultCode: Integer;
begin
  { /IM 后面参数不要给引号外再包一层，taskkill 支持 /IM "name.exe" }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM "' + ImageName + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure KillRunningApps();
begin
  { QingYi.exe 为安装版进程名；轻译.exe 为旧单文件版进程名。两者共用单实例锁，安装/卸载前都需结束 }
  KillOneImage('QingYi.exe');
  KillOneImage('轻译.exe');
  Sleep(1000);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  OldAutoStartExists := RegQueryStringValue(HKEY_CURRENT_USER, RUN_KEY, 'QingYi', OldAutoStartCmd);
  KillRunningApps();
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  NewCmd: String;
begin
  if CurStep = ssPostInstall then
  begin
    { 用户原本开了开机自启，则把自启路径切到本次安装位置；原本没开则不擅自开启 }
    if OldAutoStartExists then
    begin
      NewCmd := '"' + ExpandConstant('{app}\{#MyAppExeName}') + '" --auto-start';
      RegWriteStringValue(HKEY_CURRENT_USER, RUN_KEY, 'QingYi', NewCmd);
    end;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  KillRunningApps();
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  CurVal: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { 卸载后清理指向本安装目录的自启项，防止开机报找不到程序；用户其它路径自启不动 }
    if RegQueryStringValue(HKEY_CURRENT_USER, RUN_KEY, 'QingYi', CurVal) then
    begin
      if Pos(ExpandConstant('{app}'), CurVal) > 0 then
        RegDeleteValue(HKEY_CURRENT_USER, RUN_KEY, 'QingYi');
    end;
  end;
end;
