$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")
python -m pip install --upgrade pip pyinstaller
python -m pip install -r requirements.txt
pyinstaller --noconfirm --clean packaging/windows/peyk-win.spec
New-Item -ItemType Directory -Force -Path dist-win | Out-Null
Compress-Archive -Path dist/Peyk/* -DestinationPath "dist-win/Peyk-1.0.0-Windows-Portable.zip" -Force
if (Get-Command iscc -ErrorAction SilentlyContinue) {
  iscc packaging/windows/peyk-installer.iss
} elseif (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") {
  & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging/windows/peyk-installer.iss
}
Write-Host ">>> Windows build complete in dist-win/"
