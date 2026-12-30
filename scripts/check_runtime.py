from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import sys

parser = argparse.ArgumentParser()
parser.add_argument('--require-gpu', action='store_true')
args = parser.parse_args()

print('python:', sys.executable)
print('conda:', shutil.which('conda') or 'not found')
print('nvidia-smi:', shutil.which('nvidia-smi') or 'not found')
print('CONDA_DEFAULT_ENV:', os.getenv('CONDA_DEFAULT_ENV') or 'not set')
for name in ('torch', 'transformers', 'modelscope', 'langgraph.checkpoint.postgres', 'redis', 'qdrant_client', 'langfuse', 'phoenix', 'vllm'):
    spec = importlib.util.find_spec(name)
    print(f'{name}:', 'available' if spec else 'missing')
if importlib.util.find_spec('torch'):
    import torch
    print('torch.cuda.is_available:', torch.cuda.is_available())
    print('torch.cuda.device_count:', torch.cuda.device_count())
    if torch.cuda.is_available():
        print('device:', torch.cuda.get_device_name(0))
docker = shutil.which('docker')
if not docker and os.name == 'nt':
    candidate = os.path.join(os.environ.get('ProgramFiles', r'C:\Program Files'), 'Docker', 'Docker', 'resources', 'bin', 'docker.exe')
    if os.path.exists(candidate):
        docker = candidate
print('docker:', docker or 'not found')
if args.require_gpu:
    if not shutil.which('nvidia-smi') or not importlib.util.find_spec('torch'):
        raise SystemExit('GPU runtime is unavailable. Run inside conda activate pytorch on the GPU host.')
    import torch
    if not torch.cuda.is_available():
        raise SystemExit('PyTorch is installed but CUDA is unavailable.')
