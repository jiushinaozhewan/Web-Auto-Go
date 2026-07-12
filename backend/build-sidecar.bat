@echo off
setlocal EnableExtensions

echo ========================================
echo Building Backend for Tauri Sidecar
echo ========================================
echo.

cd /d "%~dp0"

REM 为避免 pip/python 指向不同解释器，统一使用 venv 内的 python 执行所有安装与打包。
set "VENV_DIR=%CD%\venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

REM 优先使用 Python Launcher 固定到 3.10（与后端运行环境保持一致，且更易安装依赖）。
if not exist "%VENV_PY%" (
  echo Step 0: Creating venv - prefer Python 3.10...
  where py >nul 2>nul
  if %ERRORLEVEL%==0 (
    py -3.10 -m venv "%VENV_DIR%"
  ) else (
    python -m venv "%VENV_DIR%"
  )
)

if not exist "%VENV_PY%" (
  echo.
  echo ========================================
  echo Failed to create venv!
  echo Expected: %VENV_PY%
  echo Please ensure Python 3.10 is installed and retry.
  echo ========================================
  pause
  exit /b 1
)

echo Step 1: Installing backend dependencies...
"%VENV_PY%" -m pip install -U pip setuptools wheel
"%VENV_PY%" -m pip install -r requirements.txt

echo Step 2: Installing PyInstaller...
"%VENV_PY%" -m pip install pyinstaller

echo Step 3: Installing Playwright Chromium (for packaging)...
REM 关键：把浏览器下载安装到 Playwright 包内的 .local-browsers，便于 PyInstaller 打包进 onefile。
set "PLAYWRIGHT_BROWSERS_PATH=0"
"%VENV_PY%" -m playwright install chromium

echo Step 3.1: Resolving Playwright local browsers path...
REM Windows venv 的 Playwright 本地浏览器目录是固定位置（在 site-packages 下），这里直接拼接避免 for/f 引号陷阱。
set "PW_LOCAL_BROWSERS=%VENV_DIR%\Lib\site-packages\playwright\driver\package\.local-browsers"
echo PW_LOCAL_BROWSERS=%PW_LOCAL_BROWSERS%
if not exist "%PW_LOCAL_BROWSERS%" (
  echo.
  echo ========================================
  echo Playwright browsers directory not found!
  echo Expected: %PW_LOCAL_BROWSERS%
  echo Please check network access and rerun.
  echo ========================================
  pause
  exit /b 1
)

echo Step 4: Building backend executable...
REM 防止打包时文件被占用（例如桌面端正在运行旧 sidecar）
taskkill /F /IM "auto-login-backend-x86_64-pc-windows-msvc.exe" >nul 2>nul

REM 清理旧产物，避免 PyInstaller 在覆盖/删除时 WinError 5
if exist "dist\\auto-login-backend-x86_64-pc-windows-msvc.exe" del /F /Q "dist\\auto-login-backend-x86_64-pc-windows-msvc.exe" >nul 2>nul

"%VENV_PY%" -m PyInstaller --noconfirm --onefile --console ^
  --name "auto-login-backend-x86_64-pc-windows-msvc" ^
  --add-data "app;app" ^
  --add-data "%PW_LOCAL_BROWSERS%;playwright\\driver\\package\\.local-browsers" ^
  --collect-all ddddocr ^
  --collect-all onnxruntime ^
  --collect-all Cython ^
  --collect-all paddleocr ^
  --collect-all paddle ^
  --collect-all pyclipper ^
  --collect-all imgaug ^
  --collect-all imageio ^
  --collect-all lmdb ^
  --collect-all skimage ^
  --collect-all scipy ^
  --hidden-import app.services.captcha.strategies.manual ^
  --hidden-import app.services.captcha.strategies.dddocr_text ^
  --hidden-import app.services.captcha.strategies.paddle_general ^
  --hidden-import ddddocr ^
  --hidden-import paddleocr ^
  --hidden-import paddle ^
  --hidden-import pyclipper ^
  --hidden-import imghdr ^
  --hidden-import uvicorn.logging ^
  --hidden-import uvicorn.loops ^
  --hidden-import uvicorn.loops.auto ^
  --hidden-import uvicorn.protocols ^
  --hidden-import uvicorn.protocols.http ^
  --hidden-import uvicorn.protocols.http.auto ^
  --hidden-import uvicorn.protocols.websockets ^
  --hidden-import uvicorn.protocols.websockets.auto ^
  --hidden-import uvicorn.lifespan ^
  --hidden-import uvicorn.lifespan.on ^
  run_backend.py

if not %ERRORLEVEL%==0 (
  echo.
  echo ========================================
  echo Build failed - PyInstaller errorlevel=%ERRORLEVEL%!
  echo ========================================
  pause
  exit /b 1
)

if exist "dist\\auto-login-backend-x86_64-pc-windows-msvc.exe" (
  echo.
  echo Step 5: Copying to Tauri binaries folder...

  if not exist "..\\src-tauri\\binaries" mkdir "..\\src-tauri\\binaries"
  copy /Y "dist\\auto-login-backend-x86_64-pc-windows-msvc.exe" "..\\src-tauri\\binaries\\"

  echo.
  echo ========================================
  echo Build successful!
  echo Output: src-tauri\\binaries\\auto-login-backend-x86_64-pc-windows-msvc.exe
  echo ========================================
) else (
  echo.
  echo ========================================
  echo Build failed! Check the error messages above.
  echo ========================================
)

pause
