# 설치 프로그램 시험: 조용한 설치 → 바로가기·시작프로그램 확인 → 설치본으로 보정 → 트레이 → 재설치 → 제거
$ErrorActionPreference = 'Stop'
$setup = (Resolve-Path 'dist/ScanAutoFix_Setup.exe').Path
$app = "$env:LOCALAPPDATA\Programs\ScanAutoFix"
$tray = "$app\ScanAutoFixTray.exe"
$desk = Join-Path ([Environment]::GetFolderPath('Desktop')) '책스캔 자동보정.lnk'
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) '책스캔 자동보정'
$shots = "$env:RUNNER_TEMP\shots"
New-Item -ItemType Directory -Force $shots | Out-Null

function Check($ok, $what) { if ($ok) { Write-Host "OK    $what" } else { throw "실패: $what" } }
function RunValue { (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run').ScanAutoFix }
function Trays { @(Get-Process ScanAutoFixTray -ErrorAction SilentlyContinue).Count }
function Run($exe, $argv) {
    $p = Start-Process $exe -ArgumentList $argv -PassThru
    $null = $p.Handle
    if (-not $p.WaitForExit(300000)) { throw "시간 초과: $exe $argv" }
    $p.ExitCode
}
function Shot($name) {
    try {
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
        $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
        [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen(0, 0, 0, 0, $bmp.Size)
        $bmp.Save("$shots\$name.png")
        # 로그만 볼 수 있을 때도 화면을 확인할 수 있게 작은 JPEG 로 함께 남김
        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Jpeg)
        Write-Host "SHOT $name $([Convert]::ToBase64String($ms.ToArray()))"
    } catch { Write-Host "화면 저장 건너뜀: $_" }
}

# 설치 화면 모양 확인용 그림 (설치는 하지 않고 닫음)
$w = Start-Process $setup -PassThru
Start-Sleep 8
Shot 'wizard'
taskkill /f /t /im ScanAutoFix_Setup.exe | Out-Null
Get-Process | Where-Object { $_.Name -like 'ScanAutoFix_Setup*' } | Stop-Process -Force
Start-Sleep 2

Check ((Run $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART') -eq 0) '설치'
Check (Test-Path "$app\ScanAutoFix.exe") '프로그램 파일'
Check (Test-Path "$app\사용설명서.txt") '사용설명서'
Check (Test-Path "$app\환경점검_결과.txt") '설치 중 환경 점검 실행'
Check ((Get-Content "$app\책스캔_설정.json" -Raw -Encoding utf8 | ConvertFrom-Json).ok) '환경 점검 결과 정상'
Check (Test-Path $desk) '바탕화면 바로가기'
# WScript.Shell 은 영문 Windows 에서 한글 이름 바로가기를 못 읽으므로 영문 이름으로 복사해서 확인
Copy-Item $desk "$env:RUNNER_TEMP\desk.lnk"
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut("$env:RUNNER_TEMP\desk.lnk")
Write-Host "바로가기 대상: $($lnk.TargetPath)"
Check ($lnk.TargetPath -eq "$app\ScanAutoFix.exe") '바로가기 대상'
Check (Test-Path "$menu\책스캔 자동보정.lnk") '시작 메뉴'
Check ((RunValue) -eq "`"$tray`"") '시작프로그램 등록'

# 설치본으로 실제 보정 (한글·공백 경로)
$dir = "$env:RUNNER_TEMP\한글 폴더"
New-Item -ItemType Directory -Force $dir | Out-Null
Copy-Item "$env:RUNNER_TEMP\test_book.pdf" "$dir\시험 책.pdf"
& "$app\ScanAutoFix.exe" "$dir\시험 책.pdf" --no-pause
Check ($LASTEXITCODE -eq 0) '설치본으로 보정'
python tests/verify_output.py "$dir\시험 책_정리.pdf"
Check ($LASTEXITCODE -eq 0) '보정 결과 검사'

# 로그인할 때와 똑같이, 등록된 명령으로 트레이 실행
Start-Process (RunValue).Trim('"')
Start-Sleep 8
Check ((Trays) -eq 1) '트레이가 떠 있음'
Shot 'tray'
Check ((Run $tray '--welcome') -eq 0) '두 번째 실행은 바로 끝남'
Check ((Trays) -eq 1) '트레이는 하나만'
Check ((Run $tray '--startup off') -eq 0 -and -not (RunValue)) '자동 실행 끄기'
Check ((Run $tray '--startup on') -eq 0 -and (RunValue) -eq "`"$tray`"") '자동 실행 켜기'

# 트레이가 떠 있는 채로 다시 설치 + 시작프로그램 체크 해제
Check ((Run $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS="!startup"') -eq 0) '덮어 설치'
Check (-not (RunValue)) '체크를 끄면 시작프로그램에서 빠짐'

# 트레이가 떠 있고 메뉴에서 자동 실행을 다시 켠 상태로 제거
Check ((Run $tray '--startup on') -eq 0) '메뉴에서 다시 켬'
Start-Process $tray
Start-Sleep 5
Run "$app\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' | Out-Null
for ($i = 0; $i -lt 30 -and (Test-Path $app); $i++) { Start-Sleep 1 }
if (Test-Path $app) { Get-ChildItem $app -Recurse | Select-Object -First 20 | Out-Host }
Check (-not (Test-Path $app)) '프로그램 폴더 삭제'
Check (-not (Test-Path $desk)) '바탕화면 바로가기 삭제'
Check (-not (Test-Path $menu)) '시작 메뉴 삭제'
Check (-not (RunValue)) '시작프로그램 해제'
Check ((Trays) -eq 0) '트레이 종료'
Check (Test-Path "$dir\시험 책_정리.pdf") '보정한 PDF는 그대로'
exit 0
