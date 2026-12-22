; 책스캔 자동보정 설치 프로그램 (Inno Setup 6.4 이상)
;   1) pyinstaller installer/ScanAutoFix.spec      → dist\ScanAutoFixApp
;   2) iscc /DAppVersion=3.1 installer\ScanAutoFix.iss → dist\ScanAutoFix_Setup.exe
; 이 파일은 UTF-8(BOM)로 저장해야 한글이 깨지지 않는다.
#ifndef AppVersion
  #error AppVersion 을 /DAppVersion=x.y 로 넘겨 주세요
#endif
#define AppName "책스캔 자동보정"

[Setup]
AppId={{B1E6B1B4-5E0C-4C39-9E0B-6B0B2C7F3A51}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=scan-autofix
; 관리자 권한 없이 현재 사용자에게 설치. 설정 파일을 프로그램 폴더에 쓸 수 있다.
PrivilegesRequired=lowest
DefaultDirName={autopf}\ScanAutoFix
DisableProgramGroupPage=yes
DisableDirPage=auto
; 운영체제 점검: 64비트 Windows 10 이상에서만 설치
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; 보정이 진행 중이면 설치·제거 전에 끝내 달라고 안내 (app_main.py 의 이름과 같아야 함)
AppMutex=ScanAutoFix_Converting
OutputDir=..\dist
OutputBaseFilename=ScanAutoFix_Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\ScanAutoFix.exe
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 아이콘 만들기"
Name: "startup"; Description: "시작프로그램에 등록 (Windows를 켜면 시계 옆 아이콘으로 대기)"

[InstallDelete]
; 업데이트할 때 이전 버전 부품이 섞이지 않게 함
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\ScanAutoFixApp\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\사용설명서.md"; DestDir: "{app}"; DestName: "사용설명서.txt"; Flags: ignoreversion

[Icons]
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\ScanAutoFix.exe"; WorkingDir: "{userdocs}"; Comment: "PDF를 이 아이콘 위로 끌어다 놓거나, 더블클릭해서 고르세요"; Tasks: desktopicon
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\ScanAutoFix.exe"; WorkingDir: "{userdocs}"
Name: "{autoprograms}\{#AppName}\{#AppName} (알림 영역 아이콘)"; Filename: "{app}\ScanAutoFixTray.exe"
Name: "{autoprograms}\{#AppName}\사용설명서"; Filename: "{app}\사용설명서.txt"
Name: "{autoprograms}\{#AppName}\{#AppName} 제거"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ScanAutoFix"; ValueData: """{app}\ScanAutoFixTray.exe"""; Tasks: startup
; 다시 설치하면서 체크를 끄면 기존 등록을 지움
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "ScanAutoFix"; Flags: deletevalue; Tasks: not startup
; 나중에 트레이 메뉴에서 켰더라도 제거할 때는 항상 지움
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "ScanAutoFix"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\ScanAutoFix.exe"; Parameters: "--check-only --no-pause"; StatusMsg: "PC 환경과 실행 부품을 점검하는 중입니다..."; Flags: runhidden
Filename: "{app}\ScanAutoFixTray.exe"; Parameters: "--welcome"; Description: "지금 바로 알림 영역(시계 옆)에서 실행"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im ScanAutoFixTray.exe"; Flags: runhidden; RunOnceId: "StopTray"

[UninstallDelete]
Type: files; Name: "{app}\책스캔_설정.json"
Type: files; Name: "{app}\환경점검_결과.txt"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  // 이미 떠 있는 트레이를 닫아야 파일을 새 버전으로 바꿀 수 있음
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im ScanAutoFixTray.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
  if R = 0 then
    Sleep(1000);
  Result := '';
end;
