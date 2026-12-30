from __future__ import annotations

import argparse
import json
import subprocess
from datetime import date
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from backend.app.integrations.finmemagent_bridge import FinMemAgentBridge


def run(*args: str) -> str:
    return subprocess.check_output(args, text=True).strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', default=date.today().isoformat())
    parser.add_argument('--output', default=None)
    args = parser.parse_args()
    branch = run('git', 'branch', '--show-current')
    commits = run('git', 'log', '--since=00:00', '--pretty=%h %s')
    status = run('git', 'status', '--short')
    experiment_files = sorted(str(p) for p in Path('experiments').glob('**/results*.json'))
    results = []
    for filename in experiment_files:
        try:
            results.append(json.loads(Path(filename).read_text(encoding='utf-8')))
        except Exception:
            continue
    upstream = FinMemAgentBridge().health()
    branches = run('git', 'branch', '--format=%(refname:short)')
    output = Path(args.output or f'reports/daily/{args.date}.md')
    output.parent.mkdir(parents=True, exist_ok=True)
    text = f'''# FinGraph Insight 每日工作日志 · {args.date}\n\n## Git 状态\n\n- 当前分支：`{branch}`\n- 分支列表：`{branches.replace(chr(10), ', ')}`\n- 今日提交：\n''' + ''.join(f'  - {line}\n' for line in commits.splitlines()) + '''\n## FinMemAgent 上游状态\n\n''' + ''.join(f'- {key}：{value}\n' for key, value in upstream.items()) + '''\n\n## 实验结果索引\n\n''' + ''.join(f'- `{item.get("experiment", "unknown")}`：pass={item.get("pass")}，answer_key_available={item.get("answer_key_available")}，model_called={item.get("model_called")}\n' for item in results) + '''\n## 工作区变化\n\n```text\n''' + (status or 'clean') + '''\n```\n\n## 需要补充\n\n- 人工失败样例：\n- 明日计划：\n'''
    output.write_text(text, encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
