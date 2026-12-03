"""Command-line entry; original main.py remains the collector entry point."""
import argparse
import json
import sys
from datetime import date
from pathlib import Path
from agent.harness import Harness, load_settings
from agent.models import MockModel, OpenAIModel, GeminiModel
from agent.state import Session


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='ContestPilot contest agent')
    parser.add_argument('request', nargs='?', default='대학생이 참가할 수 있는 공모전 찾아줘')
    parser.add_argument('--mode', choices=['offline', 'live'], default='offline')
    parser.add_argument('--model', choices=['mock', 'openai', 'gemini'], default='mock')
    parser.add_argument('--today', type=date.fromisoformat, help='재현 가능한 평가 기준일 YYYY-MM-DD (KST)')
    parser.add_argument('--follow-up')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    settings = load_settings()
    settings.today = args.today
    harness = Harness({'mock': MockModel, 'openai': OpenAIModel, 'gemini': GeminiModel}[args.model](), settings=settings, output=args.output)
    session = Session()
    result = harness.run(args.request, session, args.mode)
    if args.follow_up:
        result = harness.run(args.follow_up, session, args.mode)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result['finish_reason'] == 'model_or_validation_error' else 0


if __name__ == '__main__':
    raise SystemExit(main())
