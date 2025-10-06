@echo off
setlocal

:: =================================================================
:: IT Asset Disk Wipe Automation Script
:: =================================================================
:: 이 스크립트는 다음 순서로 디스크 삭제 작업을 자동 수행합니다:
:: 1. start_wipe.exe: 작업 시작을 서버에 알리고 세션 정보를 기록합니다.
:: 2. diskpart: 삭제할 디스크(Disk 0)를 초기화하고 포맷합니다.
:: 3. Sdelete64.exe: 포맷된 드라이브에 3-Pass 삭제를 수행합니다.
:: 4. end_wipe.exe: 작업 완료를 서버에 알리고 로컬 인증서를 생성합니다.
:: 5. shutdown: 5분 후 시스템을 자동으로 종료합니다.
:: =================================================================

:: 스크립트가 있는 디렉터리로 이동
cd /d "%~dp0"

echo [1/5] 작업 시작 보고를 시작합니다...
start /wait "" "start_wipe.exe"

echo.
echo [2/5] Disk 0 (첫 번째 디스크)를 포맷합니다...

:: diskpart 스크립트 생성
(
    echo select disk 0
    echo clean
    echo create partition primary
    echo format fs=ntfs quick label="WIPED"
    echo assign letter=W
) > diskpart_script.txt

:: diskpart 실행
diskpart /s diskpart_script.txt

echo.
echo [3/5] Sdelete64를 사용하여 3-Pass 삭제를 시작합니다 (시간이 오래 걸릴 수 있습니다)...
Sdelete64.exe -p 3 -c W:

echo.
echo [4/5] 작업 완료 보고를 시작합니다...
start /wait "" "end_wipe.exe"

echo.
echo [5/5] 모든 작업이 완료되었습니다. 5분 후 시스템을 종료합니다.
shutdown /s /t 300 /c "Disk wipe process completed. System will shut down in 5 minutes."

endlocal
pause