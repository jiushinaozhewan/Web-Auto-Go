@echo off
echo ========================================
echo Rust Installation Check
echo ========================================
echo.
if exist "%USERPROFILE%\.cargo\bin\rustc.exe" (
    echo [RESULT] Rust is INSTALLED
    echo.
    echo Rust version:
    "%USERPROFILE%\.cargo\bin\rustc.exe" --version
    echo.
    echo Cargo version:
    "%USERPROFILE%\.cargo\bin\cargo.exe" --version
) else (
    echo [RESULT] Rust is NOT INSTALLED
    echo.
    echo Please install Rust from: https://rustup.rs/
)
echo.
echo ========================================
pause