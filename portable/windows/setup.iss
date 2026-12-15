#ifndef BuildVersion
  #error BuildVersion required
#endif
[Setup]
AppId=FishToxicology.Desktop.{#BuildVersion}
AppName=FishToxicology
AppVersion={#BuildVersion}
AppVerName=FishToxicology {#BuildVersion}
AppPublisher=FishToxicology Research
AppPublisherURL=https://github.com/Accsy7/fish-toxicology-research
DefaultDirName={localappdata}\Programs\FishToxicology\{#BuildVersion}
DefaultGroupName=FishToxicology
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallFilesDir={app}\maintenance
UninstallDisplayIcon={app}\FishToxicology.exe
UninstallDisplayName=FishToxicology {#BuildVersion}
OutputBaseFilename=FishToxicology-Setup-{#BuildVersion}-x64
OutputDir={#BuildOutput}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no
AppMutex=Local\FishToxicology-Desktop-v2
SetupLogging=no
SetupIconFile={#BuildRoot}\software\app\FishToxicology.ico
VersionInfoVersion={#FileVersion}
VersionInfoDescription=FishToxicology desktop
ChangesAssociations=no
ChangesEnvironment=no

[Languages]
#if FileExists(GetEnv("ProgramFiles(x86)") + "\Inno Setup 6\Languages\ChineseSimplified.isl")
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupWindowTitle=安装 %1
SetupAppTitle=安装 FishToxicology
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonCancel=取消
ButtonInstall=安装(&I)
ButtonFinish=完成(&F)
WizardReady=安装确认
ReadyLabel1=将为当前 Windows 账户安装 FishToxicology {#BuildVersion}。其他版本和已有资料库将保留。
ReadyLabel2a=点击「安装」继续。本次安装不下载任何研究数据库。
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候。
FinishedHeadingLabel=已安装 [name]
FinishedLabelNoIcons=程序已安装，点击「完成」结束。
FinishedLabel=程序已安装。可以从开始菜单打开 [name]。
ConfirmUninstall=只移除桌面版 %1 及对应的快捷方式。%n%n数据库、下载断点、个人设置与导出将保留。继续卸载吗？
UninstalledAll=%1 程序已移除。资料和设置保留在原位置。

[Files]
Source: "{#BuildRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\FishToxicology {#BuildVersion}"; Filename: "{app}\FishToxicology.exe"; WorkingDir: "{app}"
Name: "{group}\恢复管理记录 {#BuildVersion}"; Filename: "{app}\Restore.exe"
Name: "{group}\卸载 FishToxicology 桌面版 {#BuildVersion}"; Filename: "{app}\Uninstall.exe"

[Run]
Filename: "{app}\FishToxicology.exe"; Description: "打开 FishToxicology"; Flags: nowait postinstall skipifsilent unchecked

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(ExpandConstant('{app}'), ExpandConstant('{localappdata}\Programs\FishToxicology\{#BuildVersion}')) <> 0 then
    Result := '程序只安装到当前用户的版本目录。请在启动后选择资料盘。';
end;
