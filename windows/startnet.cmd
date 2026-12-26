@echo off
:: =================================================================
:: Windows PE Startup Script for Disk Wipe Automation
:: =================================================================
:: This script automatically runs when WinPE starts.
:: It checks the disk controller mode (RAID vs AHCI) before
:: proceeding with the disk wipe process.
:: =================================================================
setlocal

:: Initialize WinPE networking environment
wpeinit

:: Change to the script's directory (e.g., from a USB drive)
cd /d "%~dp0"

echo.
echo =================================================================
echo == Checking Disk Controller Mode...
echo =================================================================

:: Use WMIC to check if Disk 0 is visible to the OS.
:: If not, it's likely in RAID mode or no disks are connected.
wmic diskdrive where "Index=0" get Index | find "0" > nul
if %errorlevel% neq 0 (
    goto RAID_MODE
) else (
    goto AHCI_MODE
)

:RAID_MODE
    cls
    echo.
    echo [!] WARNING: RAID Mode Detected or No Disks Found!
    echo.
    echo This tool cannot proceed because the disk controller is likely
    echo set to RAID mode in the BIOS, or no disks are visible.
    echo.
    echo Please perform the following steps:
    echo   1. Reboot the system and enter the BIOS/UEFI setup.
    echo   2. Change the SATA Operation mode from 'RAID' to 'AHCI'.
    echo   3. Save changes and reboot.
    echo   4. Run this process again.
    echo.
    echo The system will automatically reboot in 30 seconds to allow BIOS changes.
    timeout /t 30 /nobreak
    shutdown /r /t 0
    goto END

:AHCI_MODE
    echo [+] AHCI mode detected. Starting disk wipe process...
    echo.
    echo [1/5] Starting wipe session...
    start /wait "" start_wipe.exe
    echo.
    echo [2/5] Formatting Disk 0...
    (
        echo select disk 0
        echo clean
        echo create partition primary
        echo format fs=ntfs quick label="WIPED"
        echo assign letter=W
    ) > diskpart_script.txt
    diskpart /s diskpart_script.txt
    timeout /t 3 /nobreak > nul
    echo.
    echo [3/5] Starting 3-Pass secure wipe with Sdelete64 (This will take a long time)...
    Sdelete64.exe -p 3 -c W:
    if %errorlevel% neq 0 (
        echo [!] ERROR: Sdelete64 failed. Aborting.
        goto END
    )
    echo.
    echo [4/5] Finalizing wipe session...
    start /wait "" end_wipe.exe
    echo.
    echo [5/5] All tasks completed. The system will shut down in 5 minutes.
    shutdown /s /t 300 /c "Disk wipe process completed. System will shut down in 5 minutes."
    goto END

:END
endlocal