"""Run all 100 A benchmark questions with multi-model routing."""
import sys
sys.argv = ['agent', 'answer', '--split', 'A', '--limit', '100']
from agent.cli import main
main()
