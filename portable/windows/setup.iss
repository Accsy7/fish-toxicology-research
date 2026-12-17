#ifndef BuildVersion
  #error BuildVersion required
#endif
[Setup]
#ifdef SignWindows
SignTool=FishRelease
SignedUninstaller=yes
#else
#ifdef SignPathCache
SignedUninstaller=yes
SignedUninstallerDir={#SignPathCache}
#endif
#endif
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
WizardImageFile={#BuildArt}\setup-side.bmp
WizardSmallImageFile={#BuildArt}\setup-mark.bmp
WizardImageStretch=yes
CloseApplications=no
RestartApplications=no
AppMutex=Local\FishToxicology-Desktop-v2
SetupLogging=no
SetupIconFile={#BuildRoot}\software\app\FishToxicology.ico
VersionInfoVersion={#FileVersion}
VersionInfoProductName=FishToxicology Desktop
VersionInfoProductVersion={#FileVersion}
VersionInfoProductTextVersion={#BuildVersion}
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
UninstallAppTitle=卸载桌面版
UninstallAppFullTitle=卸载 %1 桌面版 {#BuildVersion}
WizardUninstalling=正在卸载
UninstallStatusLabel=正在移除 %1 桌面程序和快捷方式。
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonCancel=取消
ButtonInstall=安装(&I)
ButtonFinish=完成(&F)
WizardReady=安装确认
ReadyLabel1=将为当前 Windows 账户安装 FishToxicology {#BuildVersion}。其他版本和已有资料库将保留。
ReadyLabel2a=点击「安装」继续。本次安装不下载研究数据。
ReadyLabel2b=点击「安装」继续。本次安装不下载研究数据。
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候。
FinishedHeadingLabel=已安装 [name]
FinishedLabelNoIcons=程序已安装，点击「完成」结束。
FinishedLabel=可从开始菜单打开 [name]，新建资料库或接入已有资料。
ClickFinish=点击「完成」退出向导。
ConfirmUninstall=只移除 %1 的本版程序和快捷方式。%n%n资料库、文档、下载断点、任务记录、设置和导出均保留。%n%n确认卸载吗？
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
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := '程序位置' + NewLine + Space + ExpandConstant('{app}') + NewLine + NewLine +
            '资料库' + NewLine + Space + '首次打开时选择存放位置。可先使用独立示例库。' + NewLine + NewLine +
            '卸载' + NewLine + Space + '从开始菜单卸载本版。资料、设置与导出文件都会保留。';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(ExpandConstant('{app}'), ExpandConstant('{localappdata}\Programs\FishToxicology\{#BuildVersion}')) <> 0 then
    Result := '程序只安装到当前用户的版本目录。请在启动后选择资料盘。';
end;
