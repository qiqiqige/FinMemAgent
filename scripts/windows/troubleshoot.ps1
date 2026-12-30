$ErrorActionPreference = "Continue"
Write-Output "=== Python ==="
python --version
Write-Output "=== Conda environment ==="
conda info --envs
Write-Output "=== CUDA ==="
nvidia-smi
Write-Output "=== PyTorch ==="
python -c "import torch; print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else None)"
Write-Output "=== Packages ==="
python -c "import importlib.util; print({n:bool(importlib.util.find_spec(n)) for n in ['fastapi','langgraph','langchain','fitz','vllm','qdrant_client','redis','psycopg']})"
Write-Output "=== Model health ==="
& "$PSScriptRoot\health_qwen3.ps1"
