$ErrorActionPreference = "Continue"
$ROOT = $PSScriptRoot

Write-Host "`n=== [1/3] 打包 Python 后端 (PyInstaller) ===" -ForegroundColor Cyan
$pyExe = Join-Path $ROOT "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $pyExe)) { $pyExe = "python" }

& $pyExe -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "正在安装 PyInstaller..." -ForegroundColor Yellow
    & $pyExe -m pip install pyinstaller -i https://pypi.tuna.tsinghua.edu.cn/simple
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败" }
}

Push-Location (Join-Path $ROOT "backend")
& $pyExe -m PyInstaller `
    --noconfirm --clean --onedir --noconsole `
    --contents-directory . `
    --name deskmate-backend `
    --paths . `
    --hidden-import uvicorn.logging `
    --hidden-import uvicorn.loops.auto `
    --hidden-import uvicorn.protocols.http.auto `
    --hidden-import uvicorn.lifespan.on `
    --hidden-import settings_store `
    --hidden-import game_vision `
    --hidden-import emotion_engine `
    --hidden-import plugin_manager `
    --exclude-module faster_whisper `
    --exclude-module torch `
    --exclude-module torchaudio `
    --exclude-module torchvision `
    --exclude-module matplotlib `
    --exclude-module tkinter `
    run_server.py
$pyExit = $LASTEXITCODE
Pop-Location
if ($pyExit -ne 0) { throw "PyInstaller 打包后端失败" }

Write-Host "`n=== [2/3] 检查前端打包工具 (electron-builder) ===" -ForegroundColor Cyan
$env:ELECTRON_MIRROR = "https://npmmirror.com/mirrors/electron/"
$env:ELECTRON_BUILDER_BINARIES_MIRROR = "https://npmmirror.com/mirrors/electron-builder-binaries/"

Push-Location (Join-Path $ROOT "frontend")
if (-not (Test-Path "node_modules\electron-builder")) {
    Write-Host "正在安装 electron-builder..." -ForegroundColor Yellow
    npm install -D electron-builder --registry=https://registry.npmmirror.com
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "electron-builder 安装失败" }
}

Write-Host "`n=== [3/3] 构建前端并生成 Windows 安装包 ===" -ForegroundColor Cyan
npm run build:win
$ebExit = $LASTEXITCODE
Pop-Location
if ($ebExit -ne 0) { throw "Electron 打包失败" }

Write-Host "`n✅ 打包完成！安装包已生成在: $ROOT\release\" -ForegroundColor Green
Get-ChildItem (Join-Path $ROOT "release") -Filter "*.exe" | Select-Object Name, @{N="Size(MB)";E={[math]::Round($_.Length/1MB,1)}}