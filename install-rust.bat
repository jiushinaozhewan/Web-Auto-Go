@echo off
echo ========================================
echo Rust Auto Installer
echo ========================================
echo.
echo Downloading Rust installer...
echo.

curl -o "%TEMP%\rustup-init.exe" https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe

if exist "%TEMP%\rustup-init.exe" (
    echo.
    echo Download complete! Starting installation...
    echo.
    echo ========================================
    echo IMPORTANT: When prompted, type 1 and press Enter
    echo ========================================
    echo.
    "%TEMP%\rustup-init.exe"
) else (
    echo Download failed. Please manually download from https://rustup.rs/
)

pause