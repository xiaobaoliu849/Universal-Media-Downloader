@echo off
chcp 65001 >nul
echo Starting Universal Media Downloader build...
echo.

REM Close any running instance so dist\Universal Media Downloader.exe is not locked
taskkill /F /IM "Universal Media Downloader.exe" >nul 2>&1

REM Ensure bundled yt-dlp.exe is up to date before packaging (non-fatal if offline)
if exist "yt-dlp.exe" (
    echo Checking yt-dlp.exe updates...
    yt-dlp.exe --update-to stable
    if errorlevel 1 (
        echo [WARN] yt-dlp update skipped or offline; continuing with existing binary.
    )
    for /f "delims=" %%v in ('yt-dlp.exe --version 2^>nul') do echo Bundling yt-dlp version: %%v
    echo.
)

REM Prefer dedicated .venv-build if present
set "PYI_CMD=pyinstaller"
if exist ".venv-build\Scripts\pyinstaller.exe" (
    set "PYI_CMD=.venv-build\Scripts\pyinstaller.exe"
) else if exist ".venv\Scripts\pyinstaller.exe" (
    set "PYI_CMD=.venv\Scripts\pyinstaller.exe"
)

if "%PYI_CMD%"=="pyinstaller" (
    python -c "import PyInstaller" 2>nul
    if errorlevel 1 (
        echo Installing PyInstaller...
        pip install PyInstaller
        echo.
    )
)

REM Clean previous build artifacts
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
echo Cleaned previous build files.

REM Build application
echo Building with %PYI_CMD% ...
"%PYI_CMD%" --noconfirm --clean build_app.spec
if errorlevel 1 (
    echo.
    echo ========================================
    echo Build FAILED! Please check the error output above.
    echo ========================================
    pause
    exit /b 1
)

if exist "dist\Universal Media Downloader\Universal Media Downloader.exe" (
    echo.
    echo ========================================
    echo Build SUCCEEDED!
    echo Output: dist\Universal Media Downloader\Universal Media Downloader.exe
    echo ========================================
    echo.
    set /p choice="Open output folder? (y/n): "
    if /i "%choice%"=="y" (
        start "" "dist\Universal Media Downloader"
    )
) else (
    echo.
    echo ========================================
    echo Build FAILED! Executable not found.
    echo ========================================
    exit /b 1
)

pause
