@echo off
setlocal
set PYTHONIOENCODING=utf-8
if "%CONDA_DEFAULT_ENV%"=="pytorch" (
  echo Using active conda environment pytorch.
) else (
  echo Run this command after: conda activate pytorch
)
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
