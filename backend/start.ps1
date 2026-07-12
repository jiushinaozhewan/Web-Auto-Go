$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

# 说明：默认仅监听本机 127.0.0.1，避免无意间对局域网暴露“执行/拾取/日志删除/产物下载”等接口。
# 如确需局域网访问，可自行设置：$env:UVICORN_HOST="0.0.0.0"
$uvicornHost = if ($env:UVICORN_HOST) { $env:UVICORN_HOST } else { "127.0.0.1" }
$uvicornPort = if ($env:UVICORN_PORT) { $env:UVICORN_PORT } else { "8000" }
$enableReload = $false
if ($env:UVICORN_RELOAD) {
  $v = $env:UVICORN_RELOAD.ToString().Trim().ToLower()
  $enableReload = @("1", "true", "yes", "y") -contains $v
}

# 优先使用 Python Launcher（py）创建/管理后端 venv，并尽量固定到 Python 3.10（更易安装 Paddle/PaddleOCR 依赖）。
$pyCmd = Get-Command py -ErrorAction SilentlyContinue
$preferredPyMajorMinor = "3.10"
$venvRoot = Join-Path $PSScriptRoot "venv"
$venvPython = Join-Path $venvRoot "Scripts\\python.exe"
$venvCfg = Join-Path $venvRoot "pyvenv.cfg"

function Get-VenvPythonMajorMinor {
  param([string]$PythonExe)
  if (-not (Test-Path $PythonExe)) { return $null }
  try {
    $mm = & $PythonExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }
    return ($mm | Select-Object -First 1).ToString().Trim()
  } catch {
    return $null
  }
}

function Reset-Venv {
  if (Test-Path $venvRoot) {
    Remove-Item -Recurse -Force $venvRoot
  }
}

function Get-HealthHost {
  if ($uvicornHost -eq "0.0.0.0") { return "127.0.0.1" }
  return $uvicornHost
}

function Test-TcpPortOpen {
  param(
    [string]$HostName,
    [int]$Port
  )

  $client = $null
  try {
    $client = [System.Net.Sockets.TcpClient]::new()
    $connect = $client.BeginConnect($HostName, $Port, $null, $null)
    if (-not $connect.AsyncWaitHandle.WaitOne(500, $false)) { return $false }
    $client.EndConnect($connect)
    return $true
  } catch {
    return $false
  } finally {
    if ($client) { $client.Close() }
  }
}

function Test-BackendHealthy {
  $healthHost = Get-HealthHost
  $rootUrl = "http://${healthHost}:${uvicornPort}/"
  $healthUrl = "http://${healthHost}:${uvicornPort}/api/health"
  try {
    $root = Invoke-RestMethod -Uri $rootUrl -TimeoutSec 2
    $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
    return $root.name -eq "Web Auto Go" -and $health.status -eq "ok"
  } catch {
    return $false
  }
}

# 如已存在 venv，但不是 3.10，或 venv 结构不完整（缺少 Scripts/python.exe 等），则自动重建。
if (Test-Path $venvRoot) {
  $isIncomplete = (-not (Test-Path $venvPython)) -or (-not (Test-Path $venvCfg))
  if ($isIncomplete) {
    Write-Host "检测到已有 venv 结构不完整（缺少 python.exe/pyvenv.cfg），将重建..."
    Reset-Venv
  } else {
    $currentMm = Get-VenvPythonMajorMinor -PythonExe $venvPython
    if (-not $currentMm) {
      Write-Host "检测到已有 venv 无法启动（可能引用了已移动/已删除的 Python），将重建..."
      Reset-Venv
    } elseif ($currentMm -ne $preferredPyMajorMinor) {
      Write-Host "检测到已有 venv 使用 Python $currentMm，将重建为 Python $preferredPyMajorMinor..."
      Reset-Venv
    }
  }
}

# 创建虚拟环境（优先 py -3.10）
if (-not (Test-Path $venvRoot)) {
  if ($pyCmd) {
    & py -$preferredPyMajorMinor -V | Out-Null
    if ($LASTEXITCODE -ne 0) {
      throw "未检测到可用的 Python $preferredPyMajorMinor。请先安装 python.org 官方 Python $preferredPyMajorMinor x64（建议 3.10.13），安装时勾选 Python Launcher（py），并确认 'py -0p' 能看到 3.10 后再重试。"
    }
    & py -$preferredPyMajorMinor -m venv venv
    if ($LASTEXITCODE -ne 0) {
      throw "创建虚拟环境失败（py -$preferredPyMajorMinor -m venv venv）。请确认已安装 Python $preferredPyMajorMinor x64，且当前目录可写。"
    }
  } else {
    Write-Warning "未检测到 py 启动器，将使用默认 python 创建 venv（可能不是 $preferredPyMajorMinor，若依赖安装失败请安装 Python $preferredPyMajorMinor 并确保有 py）。"
    python -m venv venv
  }
}

if (-not (Test-Path $venvPython)) {
  # 兜底：偶发情况下 venv 创建不完整，尝试重建一次。
  Write-Host "未找到虚拟环境 Python：$venvPython，尝试重建 venv..."
  Reset-Venv
  if ($pyCmd) {
    & py -$preferredPyMajorMinor -m venv venv
  } else {
    python -m venv venv
  }
  if (-not (Test-Path $venvPython)) {
    throw "未找到虚拟环境 Python：$venvPython。请确认 Python $preferredPyMajorMinor 已安装且 venv 创建成功；若仍失败，请关闭占用 venv 的 python/uvicorn 进程后重试。"
  }
}

$healthHost = Get-HealthHost
if (Test-TcpPortOpen -HostName $healthHost -Port ([int]$uvicornPort)) {
  if (Test-BackendHealthy) {
    Write-Host "检测到后端已在 http://${healthHost}:${uvicornPort} 运行，无需重复启动。"
    exit 0
  }
  throw "端口 ${uvicornPort} 已被占用，但未通过 /api/health 健康检查。请关闭占用该端口的程序，或设置 `$env:UVICORN_PORT=`"8001`" 后重试。"
}

# 安装依赖
& $venvPython -m pip install -U pip setuptools wheel
& $venvPython -m pip install -r requirements.txt

# 修复 Windows 下 OpenCV 容易出现的“多发行版互相覆盖/残留导致 cv2 缺少常量或 __version__”问题：
# - PaddleOCR 2.7.0.3 依赖 opencv-python/opencv-contrib-python<=4.6.0.66
# - ddddocr 等依赖可能会额外拉入 opencv-python-headless，造成 cv2 文件被覆盖
# 这里强制以 4.6.0.66 的 opencv-python / opencv-contrib-python 为最终版本，保证 cv2 可用。
& $venvPython -m pip install --force-reinstall --no-deps "opencv-python==4.6.0.66" "opencv-contrib-python==4.6.0.66"
& $venvPython -c "import cv2; assert hasattr(cv2, 'INTER_NEAREST'); print('OpenCV OK:', cv2.__version__)" | Out-Null

# 安装 Playwright 浏览器
& $venvPython -m playwright install chromium

# 启动服务（Windows 下推荐通过 python -m uvicorn）
if ($enableReload) {
  & $venvPython -m uvicorn app.main:app --host $uvicornHost --port $uvicornPort --reload
} else {
  & $venvPython -m uvicorn app.main:app --host $uvicornHost --port $uvicornPort
}
