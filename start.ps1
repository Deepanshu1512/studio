# Launch ANANTVERSE STUDIO locally
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python 3.12 virtual environment..." -ForegroundColor Cyan
    uv venv --python 3.12 .venv
    uv pip install --python .venv\Scripts\python.exe -r requirements.txt
}

Write-Host ""
Write-Host "  ANANTVERSE STUDIO  |  @anant_sayar.07" -ForegroundColor White
Write-Host "  Opening http://127.0.0.1:8765" -ForegroundColor DarkGray
Write-Host ""

Start-Process "http://127.0.0.1:8765"
& ".venv\Scripts\python.exe" -m uvicorn backend.app:app --host 127.0.0.1 --port 8765
