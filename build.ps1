$ErrorActionPreference = "Stop"

Write-Host "1/3 Generating app.ico..." -ForegroundColor Cyan
python make_icon.py

Write-Host "2/3 Bundling Python app with PyInstaller..." -ForegroundColor Cyan
pyinstaller --noconfirm --clean --onedir --windowed `
    --name "DeezerRPC" `
    --icon "app.ico" `
    --collect-submodules winrt `
    deezer_rpc.py

Write-Host "3/3 Building Windows installer with Inno Setup..." -ForegroundColor Cyan
$isccPaths = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
)
$iscc = $isccPaths | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $iscc) {
    Write-Error "Inno Setup 6 (ISCC.exe) not found. Install it with: winget install JRSoftware.InnoSetup"
}

& $iscc "installer.iss"
Write-Host "`nDone! Distribute: Output\DeezerRPC_Setup.exe" -ForegroundColor Green