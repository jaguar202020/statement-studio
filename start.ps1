$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonExe = $null
$poppler = Get-Command pdftoppm -ErrorAction SilentlyContinue
if ($poppler) {
    $runtimeRoot = $poppler.Source.Split('\dependencies\')[0]
    $bundledPython = Join-Path $runtimeRoot 'dependencies\python\python.exe'
    if (Test-Path -LiteralPath $bundledPython) {
        & $bundledPython -c 'import pdfplumber'
        if ($LASTEXITCODE -eq 0) { $pythonExe = $bundledPython }
    }
}
if (-not $pythonExe) {
    $pythonExe = (Get-Command python).Source
    & $pythonExe -c 'import pdfplumber'
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Install the dependency first: python -m pip install -r requirements.txt'
        exit 1
    }
}
& $pythonExe server.py
