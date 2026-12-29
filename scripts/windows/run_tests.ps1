$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
conda run -n pytorch python -m pytest -q
