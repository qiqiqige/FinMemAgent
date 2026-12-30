from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn


if __name__ == '__main__':
    uvicorn.run(
        'backend.app.transformers_server:app',
        host=os.getenv('MODEL_SERVER_HOST', '0.0.0.0'),
        port=int(os.getenv('MODEL_PORT', '8001')),
        reload=False,
    )
