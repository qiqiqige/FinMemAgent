from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.graph.workflow import build_graph


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--experiment', default='EXP-001')
    parser.add_argument('--query', default='比较两家公司年度研发投入并给出原文依据')
    parser.add_argument('--config', default=None)
    args = parser.parse_args()
    state = build_graph().invoke({
        'thread_id': f'{args.experiment}-local',
        'query': args.query,
        'candidate_evidence': [],
        'token_budget': 4000,
        'tool_trace': [],
    })
    report_dir = Path('experiments') / args.experiment / 'results'
    report_dir.mkdir(parents=True, exist_ok=True)
    output = {
        'experiment': args.experiment,
        'status': state.get('status'),
        'answer': state.get('answer'),
        'quality': state.get('quality', {}),
        'token_used': state.get('token_used', 0),
        'trace': state.get('tool_trace', []),
        'answer_key_available': False,
    }
    path = report_dir / 'smoke.json'
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
    print(path)


if __name__ == '__main__':
    main()
