"""Save real validation outputs without overwriting original PoC evidence."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    output = ROOT / 'docs' / 'validation'
    output.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ, PYTHONIOENCODING='utf-8')
    checks = []
    commands = [('tests', ['-m', 'unittest', 'discover', '-s', 'tests', '-v']),
                ('evals', ['-m', 'evals.run']), ('preservation', ['verify_project.py'])]
    for name, arguments in commands:
        proc = subprocess.run([sys.executable, *arguments], cwd=ROOT, env=environment,
                              capture_output=True, text=True, encoding='utf-8', timeout=120)
        (output / f'{name}.txt').write_text(proc.stdout + proc.stderr, encoding='utf-8')
        checks.append({'check': name, 'exit_code': proc.returncode, 'log': f'docs/validation/{name}.txt'})
        print(f'{name}: exit {proc.returncode}', flush=True)
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'checks': checks,
              'passed': all(c['exit_code'] == 0 for c in checks),
              'actual_llm': 'not_tested: no live provider credentials supplied to validation'}
    (output / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
