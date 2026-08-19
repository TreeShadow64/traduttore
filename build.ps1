# Compila Traduttore in un eseguibile standalone (cartella dist\Traduttore\)
# e prepara lo zip da allegare a una release GitHub.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

& .\venv\Scripts\python.exe -m pip show pyinstaller *>$null
if ($LASTEXITCODE -ne 0) {
    Write-Output "Installo PyInstaller nel venv..."
    & .\venv\Scripts\python.exe -m pip install pyinstaller
}

& .\venv\Scripts\python.exe -m PyInstaller Traduttore.spec --noconfirm
if ($LASTEXITCODE -ne 0) { throw "Build PyInstaller fallita" }

$version = (Get-Content .\src\version.py -Raw) -replace '.*__version__\s*=\s*"([^"]+)".*', '$1'
$zipPath = "dist\Traduttore-v$version.zip"
if (Test-Path $zipPath) { Remove-Item $zipPath }
Compress-Archive -Path "dist\Traduttore" -DestinationPath $zipPath

Write-Output ""
Write-Output "Build pronta: dist\Traduttore\Traduttore.exe"
Write-Output "Zip per la release GitHub: $zipPath"
Write-Output "Crea una release su GitHub con tag v$version e allega questo zip."
