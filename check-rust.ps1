# Rust 安装检测脚本
$resultFile = "F:\auto-login-v2\auto-login-v2\jieguo.md"

$content = @"
# Rust 安装检测结果

**检测时间:** $(Get-Date -Format "yyyy-MM-dd HH:mm:ss")

## 1. 用户目录
$env:USERPROFILE

## 2. Cargo 目录检测
"@

$cargoExists = Test-Path "$env:USERPROFILE\.cargo"
$content += "`n- .cargo 目录存在: $cargoExists"

$rustcExists = Test-Path "$env:USERPROFILE\.cargo\bin\rustc.exe"
$content += "`n- rustc.exe 存在: $rustcExists"

$cargoExeExists = Test-Path "$env:USERPROFILE\.cargo\bin\cargo.exe"
$content += "`n- cargo.exe 存在: $cargoExeExists"

$content += "`n`n## 3. .cargo\bin 目录内容`n"

if (Test-Path "$env:USERPROFILE\.cargo\bin") {
    $files = Get-ChildItem "$env:USERPROFILE\.cargo\bin" -Name
    foreach ($f in $files) {
        $content += "- $f`n"
    }
} else {
    $content += "目录不存在`n"
}

$content += "`n## 4. 结论`n"
if ($rustcExists) {
    $content += "Rust 已安装，但 PATH 未配置正确。`n"
    $content += "`n运行以下命令修复：`n"
    $content += '```' + "`n"
    $content += '$env:PATH += ";' + $env:USERPROFILE + '\.cargo\bin"' + "`n"
    $content += '```' + "`n"
} else {
    $content += "Rust 未安装。请按以下步骤安装：`n"
    $content += "1. 访问 https://rustup.rs/`n"
    $content += "2. 下载并运行 rustup-init.exe`n"
    $content += "3. 选择 1 默认安装`n"
    $content += "4. 安装完成后重新打开 PowerShell`n"
}

$content | Out-File -FilePath $resultFile -Encoding UTF8
Write-Host "检测完成！结果已保存到: $resultFile"
