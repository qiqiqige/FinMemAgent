from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--model-id', default='Qwen/Qwen3-0.6B')
    parser.add_argument('--cache-dir', default='models/modelscope')
    args = parser.parse_args()
    from modelscope import snapshot_download
    path = snapshot_download(args.model_id, cache_dir=args.cache_dir)
    print(path)


if __name__ == '__main__':
    main()
