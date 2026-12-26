# 重新打包 轻译.exe（需要 Python 3.11+，已安装 requirements）
# 用法：在 PowerShell 中执行  .\build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$root = (Get-Location).Path
$exe  = Join-Path $root "轻译.exe"
$tmp  = Join-Path $root "build_tmp"
$ocr  = Join-Path $root "components\ocr"
$lic  = Join-Path $root "licenses\THIRD_PARTY_LICENSES.txt"
if (-not (Test-Path (Join-Path $ocr "runtime\lw_ppocr_c.dll"))) { throw "缺少离线 OCR 组件：$ocr" }
if (-not (Test-Path $lic)) { throw "缺少第三方许可声明文件：$lic（请先运行 licenses\build_licenses.py）" }

if (Test-Path $exe) { Remove-Item $exe -Force }
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }

python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name "轻译" `
  --icon (Join-Path $root "assets\logo.ico") `
  --distpath $root `
  --workpath $tmp `
  --specpath $tmp `
  --paths (Join-Path $root "src") `
  --add-data ($ocr + ";components/ocr") `
  --add-data ($lic + ";licenses") `
  --hidden-import uia_gen.UIAutomationClient `
  --hidden-import uia_gen._944DE083_8FB8_45CF_BCB7_C477ACB2F897_0_1_0 `
  --collect-submodules comtypes `
  --exclude-module tkinter `
  --exclude-module numpy `
  --exclude-module matplotlib `
  (Join-Path $root "src\main.py")

if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "构建完成：$exe"
