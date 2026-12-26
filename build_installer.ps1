# Build QingYi Windows installer (onedir + Inno Setup). Usage: .\build_installer.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
python (Join-Path $PSScriptRoot "installer\build_installer.py") @args
if ($LASTEXITCODE -ne 0) { throw "Installer build failed" }
