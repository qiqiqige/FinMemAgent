param(
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

if (-not $PythonPath) {
    $candidate = Get-Command python -ErrorAction SilentlyContinue
    if (-not $candidate) {
        throw "Python was not found. Activate the pytorch Conda environment or pass -PythonPath."
    }
    $PythonPath = $candidate.Source
}

& $PythonPath -m pytest -q tests/test_frontend_contract.py
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Output "Frontend static contract validation passed."
